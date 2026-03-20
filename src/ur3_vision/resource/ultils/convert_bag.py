import pyrealsense2 as rs
import numpy as np
import cv2
import os
import json
import subprocess
import argparse
from pathlib import Path

class BagDataExtractor:
    def __init__(self, input_dir, output_dir=None, extract_depth=True, extract_frames=True, extract_video=True):
        self.input_dir = Path(input_dir)
        self.output_dir = Path(output_dir) if output_dir else self.input_dir.parent / f"{self.input_dir.name}_converted"
        self.extract_depth = extract_depth
        self.extract_frames = extract_frames
        self.extract_video = extract_video
        
        # Tạo thư mục output nếu chưa có
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        # Kiểm tra FFmpeg để convert H.264
        self.has_ffmpeg = self._check_ffmpeg()

    def _check_ffmpeg(self):
        try:
            subprocess.run(['ffmpeg', '-version'], capture_output=True)
            return True
        except:
            return False

    def find_all_bags(self):
        """Tìm tất cả file .bag trong thư mục gốc và các thư mục con."""
        return list(self.input_dir.rglob("*.bag"))

    def process_all(self):
        bag_files = self.find_all_bags()
        print(f"📂 Tìm thấy {len(bag_files)} file .bag. Bắt đầu trích xuất...")

        for bag_path in bag_files:
            self.extract_single_bag(bag_path)
            
        print("\n✅ Hoàn thành trích xuất toàn bộ dữ liệu!")

    def extract_single_bag(self, bag_path):
        # Tạo cấu trúc thư mục tương ứng trong output_dir (cùng cấp với file .bag)
        relative_path = bag_path.relative_to(self.input_dir)
        output_dir = self.output_dir / relative_path.parent
        
        # Tạo các thư mục con
        output_dir.mkdir(parents=True, exist_ok=True)
        
        rgb_dir = None
        depth_dir = None
        
        if self.extract_frames:
            rgb_dir = output_dir / "rgb_frames"
            rgb_dir.mkdir(parents=True, exist_ok=True)
        
        if self.extract_depth:
            depth_dir = output_dir / "depth_data"
            depth_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n⚙️ Đang xử lý: {bag_path.name}")

        # Cấu hình pipeline để đọc từ file .bag
        pipeline = rs.pipeline()
        config = rs.config()
        # Thay repeat_flow bằng repeat_playback
        config.enable_device_from_file(str(bag_path), repeat_playback=False)
                
        # Cấu hình stream
        config.enable_all_streams()
        
        profile = pipeline.start(config)
        playback = profile.get_device().as_playback()
        playback.set_real_time(False) # Đọc nhanh nhất có thể, không phụ thuộc thời gian thực

        align = rs.align(rs.stream.color) if self.extract_depth else None
        
        metadata = {
            "video_name": bag_path.stem,
            "total_frames": 0,
            "frames": []
        }

        # Khởi tạo VideoWriter (Dùng mp4v trước rồi convert H.264 sau cho chắc chắn)
        temp_video_path = output_dir / "temp_video.mp4" if self.extract_video else None
        final_video_path = output_dir / "video_h264.mp4" if self.extract_video else None
        video_writer = None
        
        frame_count = 0

        try:
            while True:
                # Lấy frame
                success, frames = pipeline.try_wait_for_frames(timeout_ms=5000)
                if not success:
                    break

                # Xử lý frames tùy theo có cần depth hay không
                if self.extract_depth:
                    aligned_frames = align.process(frames)
                    color_frame = aligned_frames.get_color_frame()
                    depth_frame = aligned_frames.get_depth_frame()
                    
                    if not color_frame or not depth_frame:
                        continue
                    
                    color_image = np.asanyarray(color_frame.get_data())
                    depth_data = np.asanyarray(depth_frame.get_data())
                else:
                    color_frame = frames.get_color_frame()
                    if not color_frame:
                        continue
                    
                    color_image = np.asanyarray(color_frame.get_data())
                    depth_data = None

                # Khởi tạo VideoWriter ở frame đầu tiên
                if self.extract_video and video_writer is None:
                    h, w = color_image.shape[:2]
                    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
                    video_writer = cv2.VideoWriter(str(temp_video_path), fourcc, 30, (w, h))

                # Lưu ảnh RGB nếu được yêu cầu
                rgb_filename = None
                if self.extract_frames:
                    rgb_filename = f"frame_{frame_count:05d}.jpg"
                    cv2.imwrite(str(rgb_dir / rgb_filename), color_image)

                # Lưu dữ liệu Depth (.npy) nếu được yêu cầu
                depth_filename = None
                if self.extract_depth and depth_data is not None:
                    depth_filename = f"depth_{frame_count:05d}.npy"
                    np.save(str(depth_dir / depth_filename), depth_data)

                # Ghi vào video
                if self.extract_video and video_writer:
                    video_writer.write(color_image)

                # Cập nhật metadata
                frame_info = {
                    "frame_index": frame_count,
                    "timestamp": frames.get_timestamp()
                }
                if rgb_filename:
                    frame_info["rgb_file"] = rgb_filename
                if depth_filename:
                    frame_info["depth_file"] = depth_filename
                
                metadata["frames"].append(frame_info)

                frame_count += 1
                if frame_count % 30 == 0:
                    print(f"   > Đã xử lý {frame_count} frames...", end="\r")

        except Exception as e:
            print(f"\n❌ Lỗi khi đọc frame: {e}")
        finally:
            if video_writer:
                video_writer.release()
            pipeline.stop()

        # Lưu metadata.json
        metadata["total_frames"] = frame_count
        with open(output_dir / "metadata.json", "w") as f:
            json.dump(metadata, f, indent=4)

        # Convert sang H.264 nếu có ffmpeg
        if self.extract_video and self.has_ffmpeg and temp_video_path and temp_video_path.exists():
            self._convert_h264(temp_video_path, final_video_path)

        print(f"\n✨ Xong! Đã trích xuất {frame_count} frames đồng bộ.")

    def _convert_h264(self, input_path, output_path):
        print(f"   🔄 Đang chuyển đổi sang H.264...")
        cmd = [
            'ffmpeg', '-y', '-i', str(input_path),
            '-c:v', 'libx264', '-crf', '23', '-pix_fmt', 'yuv420p',
            str(output_path)
        ]
        res = subprocess.run(cmd, capture_output=True)
        if res.returncode == 0:
            input_path.unlink() # Xóa file tạm

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Trích xuất dữ liệu từ RealSense .bag files",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Ví dụ:
  python convert_bag.py datasets -o output_data
  python convert_bag.py datasets -o output_data --no-depth
  python convert_bag.py datasets -o output_data --no-frames
  python convert_bag.py datasets --video-only
        """)
    
    parser.add_argument("input_dir", 
                        help="Thư mục chứa file .bag (tìm kiếm đệ quy)")
    parser.add_argument("-o", "--output", 
                        help="Thư mục output (mặc định: <input_dir>_converted)")
    parser.add_argument("--no-depth", 
                        action="store_true",
                        help="Không trích xuất dữ liệu depth")
    parser.add_argument("--no-frames", 
                        action="store_true",
                        help="Không trích xuất RGB frames riêng lẻ")
    parser.add_argument("--video-only", 
                        action="store_true",
                        help="Chỉ tạo video RGB (không lưu frames và depth)")
    parser.add_argument("--no-video", 
                        action="store_true",
                        help="Không tạo video RGB (chỉ lưu frames và depth)")
    
    args = parser.parse_args()
    
    # Xử lý video-only và no-video flags
    extract_depth = not args.no_depth and not args.video_only
    extract_frames = not args.no_frames and not args.video_only
    extract_video = not args.no_video and not args.video_only
    
    print("⚙️ Cấu hình:")
    print(f"   Input: {args.input_dir}")
    print(f"   Output: {args.output or args.input_dir + '_converted'}")
    print(f"   Trích xuất Depth: {'✅' if extract_depth else '❌'}")
    print(f"   Trích xuất RGB Frames: {'✅' if extract_frames else '❌'}")
    print(f"   Tạo Video RGB: {'✅' if extract_video else '❌'}")
    print()
    
    extractor = BagDataExtractor(
        input_dir=args.input_dir,
        output_dir=args.output,
        extract_depth=extract_depth,
        extract_frames=extract_frames,
        extract_video=extract_video
    )
    extractor.process_all()