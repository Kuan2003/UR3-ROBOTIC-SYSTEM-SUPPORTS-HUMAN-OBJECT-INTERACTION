import os
import json
from pathlib import Path
import argparse

def create_dataset_metadata(datasets_dir, output_file="dataset_metadata.json", format_type="json"):
    """
    Tạo file metadata tổng hợp cho toàn bộ dataset.
    
    Args:
        datasets_dir: Thư mục gốc chứa các thư mục category (canceled, pick_up, etc.)
        output_file: Tên file output
        format_type: Định dạng output ('json' hoặc 'csv')
    """
    datasets_path = Path(datasets_dir)
    
    # Danh sách để lưu tất cả metadata
    all_samples = []
    
    # Lấy tất cả các category folders
    category_folders = [f for f in datasets_path.iterdir() if f.is_dir()]
    
    print(f"📂 Tìm thấy {len(category_folders)} categories")
    
    for category_folder in sorted(category_folders):
        category_name = category_folder.name
        print(f"\n⚙️ Đang xử lý category: {category_name}")
        
        # Lấy tất cả các video folders trong category
        video_folders = [f for f in category_folder.iterdir() if f.is_dir()]
        
        for video_folder in sorted(video_folders):
            video_name = video_folder.name
            
            # Đọc metadata.json nếu có
            metadata_file = video_folder / "metadata.json"
            if metadata_file.exists():
                with open(metadata_file, 'r') as f:
                    video_metadata = json.load(f)
                
                frames = video_metadata.get("frames", [])
                
                for frame_info in frames:
                    frame_index = frame_info.get("frame_index")
                    rgb_file = frame_info.get("rgb_file")
                    depth_file = frame_info.get("depth_file")
                    timestamp = frame_info.get("timestamp")
                    
                    # Tạo đường dẫn tương đối từ thư mục datasets
                    sample = {
                        "category": category_name,
                        "video_name": video_name,
                        "frame_index": frame_index,
                        "timestamp": timestamp
                    }
                    
                    # Thêm đường dẫn RGB nếu có
                    if rgb_file:
                        rgb_path = f"{category_name}/{video_name}/rgb_frames/{rgb_file}"
                        sample["rgb_path"] = rgb_path
                    
                    # Thêm đường dẫn Depth nếu có
                    if depth_file:
                        depth_path = f"{category_name}/{video_name}/depth_data/{depth_file}"
                        sample["depth_path"] = depth_path
                    
                    # Thêm đường dẫn video nếu có
                    video_path = video_folder / "video_h264.mp4"
                    if video_path.exists():
                        sample["video_path"] = f"{category_name}/{video_name}/video_h264.mp4"
                    
                    all_samples.append(sample)
                
                print(f"   ✓ {video_name}: {len(frames)} frames", end="\r")
            else:
                print(f"   ⚠️ {video_name}: Không tìm thấy metadata.json")
    
    print(f"\n\n📊 Tổng cộng: {len(all_samples)} samples từ {len(category_folders)} categories")
    
    # Lưu file output
    output_path = datasets_path.parent / output_file
    
    if format_type == "json":
        # Lưu dạng JSON
        output_data = {
            "dataset_info": {
                "total_samples": len(all_samples),
                "total_categories": len(category_folders),
                "categories": [f.name for f in sorted(category_folders)]
            },
            "samples": all_samples
        }
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, indent=2, ensure_ascii=False)
        
        print(f"✅ Đã lưu metadata dạng JSON: {output_path}")
    
    elif format_type == "csv":
        # Lưu dạng CSV
        import csv
        
        # Xác định tất cả các fields có thể có
        fieldnames = ["category", "video_name", "frame_index", "timestamp", 
                     "rgb_path", "depth_path", "video_path"]
        
        with open(output_path.with_suffix('.csv'), 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(all_samples)
        
        print(f"✅ Đã lưu metadata dạng CSV: {output_path.with_suffix('.csv')}")
    
    # Tạo thống kê theo category
    stats_by_category = {}
    for sample in all_samples:
        cat = sample["category"]
        stats_by_category[cat] = stats_by_category.get(cat, 0) + 1
    
    print("\n📈 Thống kê theo category:")
    for cat, count in sorted(stats_by_category.items()):
        print(f"   {cat}: {count} samples")
    
    return output_path

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Tạo file metadata tổng hợp cho dataset",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Ví dụ:
  python create_dataset_metadata.py datasets
  python create_dataset_metadata.py datasets -o my_dataset.json
  python create_dataset_metadata.py datasets --format csv
  python create_dataset_metadata.py datasets -o dataset.csv --format csv
        """)
    
    parser.add_argument("datasets_dir", 
                        help="Thư mục gốc chứa các category folders")
    parser.add_argument("-o", "--output", 
                        default="dataset_metadata.json",
                        help="Tên file output (mặc định: dataset_metadata.json)")
    parser.add_argument("--format", 
                        choices=["json", "csv"],
                        default="json",
                        help="Định dạng output: json hoặc csv (mặc định: json)")
    
    args = parser.parse_args()
    
    # Tạo metadata
    create_dataset_metadata(
        datasets_dir=args.datasets_dir,
        output_file=args.output,
        format_type=args.format
    )
