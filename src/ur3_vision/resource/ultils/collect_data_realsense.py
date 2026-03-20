# Collect video data from Intel RealSense D435 with flexible recording modes
import cv2
import os
import time
import datetime
import numpy as np
import json
import subprocess
import shutil

try:
    import pyrealsense2 as rs
    REALSENSE_AVAILABLE = True
except ImportError:
    REALSENSE_AVAILABLE = False
    print("⚠️ Warning: pyrealsense2 not installed. Please install with: pip install pyrealsense2")

class RealSenseVideoRecorder:
    def __init__(self, label, method='auto', duration=5, output_dir='./datasets', fps=30, 
                 rgb_resolution=(640, 480), depth_resolution=(640, 480), 
                 record_depth=True, depth_colormap=True, start_delay=None):
        """
        Initialize RealSense D435 video recorder for data collection compatible with labeling tools.
        
        Args:
            label (str): The label for the collected data (used as subdirectory name).
            method (str): Recording method - 'auto' or 'manual'
            duration (int): Duration in seconds for auto recording mode.
            output_dir (str): Directory to save the collected data.
            fps (int): Frames per second for video recording.
            rgb_resolution (tuple): RGB camera resolution (width, height).
            depth_resolution (tuple): Depth camera resolution (width, height).
            record_depth (bool): Whether to record depth stream.
            depth_colormap (bool): Whether to apply colormap to depth for visualization.
            start_delay (int or None): Delay in seconds before starting recording after pressing 's'. None = no delay.
        """
        if not REALSENSE_AVAILABLE:
            raise ImportError("pyrealsense2 is required. Install with: pip install pyrealsense2")
            
        self.label = label
        self.method = method.lower()
        self.duration = duration
        self.output_dir = output_dir
        self.fps = fps
        self.rgb_resolution = rgb_resolution
        self.depth_resolution = depth_resolution
        self.record_depth = record_depth
        self.depth_colormap = depth_colormap
        self.start_delay = start_delay
        
        # Create output directory
        self.label_dir = os.path.join(output_dir, label)
        os.makedirs(self.label_dir, exist_ok=True)
        
        # Recording state variables
        self.is_recording = False
        self.rgb_writer = None
        self.start_time = None
        self.video_count = 0
        self.countdown_active = False
        self.countdown_start_time = None
        
        # RealSense pipeline and config
        self.pipeline = None
        self.config = None
        self.align = None
        self.recorder = None  # For .bag file recording
        
        # Camera info
        self.camera_info = {}
        
        # Per video variables
        self.frame_index = 0
        self.timestamp_records = []
        self.depth_dir = None
        self.meta_file = None
        self.temp_video_file = None  # Temporary video file if conversion needed
        self.final_video_file = None  # Final H.264 video file
        self.missing_depth_count = 0  # Track missing depth frames
        self.last_fps_time = None  # For FPS calculation
        self.fps_counter = 0  # Frame counter for FPS
        self.actual_fps = 0.0  # Actual FPS
        
    def _initialize_realsense(self):
        """Initialize RealSense camera pipeline."""
        try:
            # Create a pipeline
            self.pipeline = rs.pipeline()
            
            # Create a config and configure the pipeline streams
            self.config = rs.config()
            
            # Check if RealSense device is connected
            ctx = rs.context()
            devices = ctx.query_devices()
            if len(devices) == 0:
                raise RuntimeError("No RealSense device connected!")
            
            device = devices[0]
            self.camera_info = {
                'name': device.get_info(rs.camera_info.name),
                'serial': device.get_info(rs.camera_info.serial_number),
                'firmware': device.get_info(rs.camera_info.firmware_version)
            }
            
            # Configure RGB stream
            self.config.enable_stream(rs.stream.color, 
                                    self.rgb_resolution[0], self.rgb_resolution[1], 
                                    rs.format.bgr8, self.fps)
            
            # Configure depth stream if required
            if self.record_depth:
                self.config.enable_stream(rs.stream.depth, 
                                        self.depth_resolution[0], self.depth_resolution[1], 
                                        rs.format.z16, self.fps)
                
                # Create an align object to align depth frames to color frames
                self.align = rs.align(rs.stream.color)
            
            # Start streaming
            profile = self.pipeline.start(self.config)
            
            # Get depth sensor for depth units (if depth is enabled)
            if self.record_depth:
                depth_sensor = profile.get_device().first_depth_sensor()
                self.depth_scale = depth_sensor.get_depth_scale()
                print(f"📏 Depth Scale: {self.depth_scale}")
            
            # Store profile for recorder
            self.profile = profile
            
            return True
            
        except Exception as e:
            print(f"❌ Error initializing RealSense: {e}")
            return False
    
    def _check_ffmpeg_available(self):
        """Check if ffmpeg is available for video conversion."""
        try:
            result = subprocess.run(['ffmpeg', '-version'], 
                                  capture_output=True, 
                                  text=True, 
                                  timeout=5)
            return result.returncode == 0
        except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.SubprocessError):
            return False
    
    def _convert_to_h264(self, input_file, output_file):
        """Convert video to H.264 format using ffmpeg."""
        if not os.path.exists(input_file):
            raise FileNotFoundError(f"Input video file not found: {input_file}")
        
        print(f"🔄 Converting video to H.264 format...")
        print(f"   Input: {os.path.basename(input_file)}")
        print(f"   Output: {os.path.basename(output_file)}")
        
        # Use ffmpeg to convert to H.264
        # -c:v libx264: Use H.264 codec
        # -preset medium: Balance between speed and compression
        # -crf 23: Good quality (lower = better quality, 18-28 is typical range)
        # -pix_fmt yuv420p: Ensure compatibility with most players
        # -movflags +faststart: Enable fast start for web playback
        cmd = [
            'ffmpeg', '-y',  # -y to overwrite output file
            '-i', input_file,
            '-c:v', 'libx264',
            '-preset', 'medium',
            '-crf', '23',
            '-pix_fmt', 'yuv420p',
            '-movflags', '+faststart',
            '-c:a', 'copy',  # Copy audio if present (usually none for RealSense)
            output_file
        ]
        
        try:
            result = subprocess.run(cmd, 
                                  capture_output=True, 
                                  text=True, 
                                  timeout=300)  # 5 minute timeout
            
            if result.returncode == 0:
                # Remove temporary file if conversion successful
                if os.path.exists(output_file) and input_file != output_file:
                    try:
                        os.remove(input_file)
                        print(f"✅ Conversion successful! Removed temporary file.")
                    except Exception as e:
                        print(f"⚠️ Warning: Could not remove temp file: {e}")
                return True
            else:
                print(f"❌ FFmpeg conversion failed:")
                print(f"   {result.stderr}")
                return False
                
        except subprocess.TimeoutExpired:
            print(f"❌ FFmpeg conversion timed out")
            return False
        except Exception as e:
            print(f"❌ Error during conversion: {e}")
            return False
    
    def _create_video_writers(self):
        """Create video writers for RGB or .bag recorder for depth recording."""
        # Generate unique filename with timestamp
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Create video directory
        video_dir = os.path.join(self.label_dir, f"video{self.video_count:03d}")
        os.makedirs(video_dir, exist_ok=True)
        
        filenames = []
        
        if self.record_depth:
            # When recording depth, use .bag file format (RealSense native)
            bag_filename = os.path.join(video_dir, f"{self.label}_{timestamp}.bag")
            
            # Create recorder for .bag file
            # Recorder needs to be created from the device, not pipeline
            try:
                device = self.profile.get_device()
                self.recorder = rs.recorder(bag_filename, device)
                print(f"✅ Created .bag recorder: {os.path.basename(bag_filename)}")
                filenames = [bag_filename]
            except Exception as e:
                raise RuntimeError(f"❌ Failed to create .bag recorder: {e}")
            
            # No RGB writer or depth directory needed when using .bag
            self.rgb_writer = None
            self.depth_dir = None
            self.temp_video_file = None
            self.final_video_file = None
            
        else:
            # When NOT recording depth, use RGB video (H.264)
            # Try H.264 codecs first (required for labeling tools like Roboflow, Label Studio)
            h264_codecs = [
                ('H264', '.mp4'),  # H.264 codec
                ('avc1', '.mp4'),  # H.264 variant
                ('X264', '.mp4'),  # x264 encoder
            ]
            
            # Fallback codecs (will be converted to H.264 later)
            fallback_codecs = [
                ('mp4v', '.mp4'),  # MPEG-4 Part 2
                ('XVID', '.avi'),  # Xvid codec
                ('MJPG', '.avi'),  # Motion JPEG - always works
            ]
            
            # RGB directory and writer
            rgb_dir = os.path.join(video_dir, "rgb")
            os.makedirs(rgb_dir, exist_ok=True)
            
            # Final H.264 video filename
            final_filename = os.path.join(rgb_dir, f"{self.label}_rgb_{timestamp}.mp4")
            
            # Try to create video writer with H.264 codecs first
            self.rgb_writer = None
            temp_filename = None
            used_codec = None
            needs_conversion = False
            
            # First, try H.264 codecs - use final filename directly
            for codec, ext in h264_codecs:
                try:
                    fourcc = cv2.VideoWriter_fourcc(*codec)
                    # Try to write directly to final filename
                    self.rgb_writer = cv2.VideoWriter(final_filename, fourcc, self.fps, self.rgb_resolution)
                    
                    # Verify writer was created successfully
                    if self.rgb_writer.isOpened():
                        used_codec = codec
                        print(f"✅ Using H.264 codec: {codec} for video recording")
                        self.temp_video_file = None
                        self.final_video_file = final_filename
                        break
                    else:
                        self.rgb_writer.release()
                        self.rgb_writer = None
                except Exception as e:
                    if self.rgb_writer:
                        self.rgb_writer.release()
                        self.rgb_writer = None
                    continue
            
            # If H.264 codecs failed, try fallback codecs (will convert later)
            if self.rgb_writer is None or not self.rgb_writer.isOpened():
                print("⚠️ H.264 codecs not available, using fallback codec (will convert to H.264)...")
                
                # Check if ffmpeg is available
                if not self._check_ffmpeg_available():
                    print("⚠️ Warning: ffmpeg not found. Video may not be in H.264 format.")
                    print("   Install ffmpeg: sudo apt-get install ffmpeg (Ubuntu/Debian)")
                    print("   or: brew install ffmpeg (macOS)")
                
                for codec, ext in fallback_codecs:
                    try:
                        fourcc = cv2.VideoWriter_fourcc(*codec)
                        temp_filename = os.path.join(rgb_dir, f"{self.label}_rgb_{timestamp}_temp{ext}")
                        self.rgb_writer = cv2.VideoWriter(temp_filename, fourcc, self.fps, self.rgb_resolution)
                        
                        # Verify writer was created successfully
                        if self.rgb_writer.isOpened():
                            used_codec = codec
                            print(f"✅ Using fallback codec: {codec} (will convert to H.264)")
                            self.temp_video_file = temp_filename
                            self.final_video_file = final_filename
                            needs_conversion = True
                            break
                        else:
                            self.rgb_writer.release()
                            self.rgb_writer = None
                    except Exception as e:
                        if self.rgb_writer:
                            self.rgb_writer.release()
                            self.rgb_writer = None
                        continue
            
            # If all codecs failed, raise an error
            if self.rgb_writer is None or not self.rgb_writer.isOpened():
                raise RuntimeError("❌ Failed to create video writer with any available codec. "
                                 "Please check OpenCV installation and codec support.")
            
            filenames = [final_filename]  # Always return final filename
            self.recorder = None
        
        # Metadata file (only for RGB video mode)
        if not self.record_depth:
            self.meta_file = os.path.join(video_dir, "timestamp.json")
        else:
            self.meta_file = None
        
        # Reset per video variables
        self.frame_index = 0
        self.timestamp_records = []
        self.missing_depth_count = 0
        self.last_fps_time = None
        self.fps_counter = 0
        self.actual_fps = 0.0
        
        self.video_count += 1
        return filenames
    
    def _start_countdown(self):
        """Start countdown before recording."""
        if not self.is_recording and not self.countdown_active:
            if self.start_delay is None or self.start_delay <= 0:
                # No delay, start recording immediately
                return self._start_recording_immediately()
            else:
                # Start countdown
                self.countdown_active = True
                self.countdown_start_time = time.time()
                print(f"⏰ COUNTDOWN STARTED: {self.start_delay} seconds...")
                return True
        return False
        
    def _start_recording_immediately(self):
        """Start video recording immediately without countdown."""
        if not self.is_recording:
            filenames = self._create_video_writers()
            self.is_recording = True
            self.start_time = time.time()
            # Reset FPS tracking
            self.last_fps_time = None
            self.fps_counter = 0
            self.actual_fps = 0.0
            print(f"🔴 RECORDING STARTED:")
            for filename in filenames:
                print(f"   📁 {os.path.basename(filename)}")
            return True
        return False
        
    def _start_recording(self):
        """Start video recording (legacy method for compatibility)."""
        return self._start_countdown()
        
    def _check_countdown(self):
        """Check if countdown should end and start recording."""
        if self.countdown_active and self.countdown_start_time:
            elapsed = time.time() - self.countdown_start_time
            if elapsed >= self.start_delay:
                self.countdown_active = False
                self.countdown_start_time = None
                return self._start_recording_immediately()
        return False
    
    def _stop_recording(self):
        """Stop video recording and convert to H.264 if needed."""
        if self.is_recording:
            # Stop .bag recorder if recording depth
            if self.recorder:
                try:
                    self.recorder.pause()
                    print(f"✅ .bag recording stopped")
                except Exception as e:
                    print(f"⚠️ Warning: Error stopping .bag recorder: {e}")
                self.recorder = None
            
            # Stop RGB video writer if recording RGB only
            if self.rgb_writer:
                self.rgb_writer.release()
                self.rgb_writer = None
                
            self.is_recording = False
            duration = time.time() - self.start_time
            print(f"⏹️ RECORDING STOPPED - Duration: {duration:.1f}s")
            
            # Print statistics
            total_frames = self.frame_index
            duration = time.time() - self.start_time
            actual_fps = total_frames / duration if duration > 0 else 0
            
            print(f"📊 Frame Statistics:")
            if self.record_depth:
                print(f"   Format: .bag file (RGB + Depth)")
            else:
                print(f"   Total RGB frames: {total_frames}")
            print(f"   Duration: {duration:.2f}s")
            print(f"   Target FPS: {self.fps}")
            print(f"   Actual FPS: {actual_fps:.2f} ({actual_fps*100.0/self.fps:.1f}% of target)")
            
            # Convert to H.264 if needed (only for RGB video mode)
            if not self.record_depth and self.temp_video_file and self.final_video_file:
                if os.path.exists(self.temp_video_file):
                    if self._check_ffmpeg_available():
                        success = self._convert_to_h264(self.temp_video_file, self.final_video_file)
                        if not success:
                            print(f"⚠️ Warning: Conversion failed. Keeping original file: {self.temp_video_file}")
                            # Rename temp file to final name if conversion failed
                            try:
                                if os.path.exists(self.temp_video_file):
                                    shutil.move(self.temp_video_file, self.final_video_file)
                            except Exception as e:
                                print(f"⚠️ Could not rename temp file: {e}")
                    else:
                        print(f"⚠️ Warning: ffmpeg not available. Video may not be in H.264 format.")
                        print(f"   File saved as: {self.temp_video_file}")
                        # Try to rename anyway
                        try:
                            if os.path.exists(self.temp_video_file):
                                shutil.move(self.temp_video_file, self.final_video_file)
                                print(f"   Renamed to: {self.final_video_file}")
                        except Exception as e:
                            print(f"⚠️ Could not rename temp file: {e}")
            
            # Save metadata for RGB-depth sync (only for RGB video mode)
            if self.meta_file:
                with open(self.meta_file,'w') as f:
                    json.dump({
                        "label":self.label,
                        "fps":self.fps,
                        "depth_scale":getattr(self,'depth_scale',None),
                        "frames":self.timestamp_records
                    }, f)
            
            self.depth_dir = None
            self.meta_file = None
            self.temp_video_file = None
            self.final_video_file = None
            self.missing_depth_count = 0
            return True
        return False
    
    def _process_depth_frame(self, depth_frame):
        """Process depth frame for visualization and recording."""
        # Convert to numpy array
        depth_image = np.asanyarray(depth_frame.get_data())
        
        if self.depth_colormap:
            # Apply colormap for better visualization
            depth_colormap = cv2.applyColorMap(cv2.convertScaleAbs(depth_image, alpha=0.03), cv2.COLORMAP_JET)
            return depth_colormap
        else:
            # Convert to 3-channel grayscale for video writer
            depth_normalized = cv2.convertScaleAbs(depth_image, alpha=0.03)
            return cv2.cvtColor(depth_normalized, cv2.COLOR_GRAY2BGR)
    
    def _draw_ui(self, frame, depth_info=None):
        """Draw UI elements on the frame."""
        # Create overlay
        overlay = frame.copy()
        
        # Status bar background
        cv2.rectangle(overlay, (0, 0), (frame.shape[1], 80), (0, 0, 0), -1)
        
        # Recording status
        if self.countdown_active:
            # Yellow countdown indicator
            cv2.circle(overlay, (20, 25), 8, (0, 255, 255), -1)
            elapsed = time.time() - self.countdown_start_time
            remaining = max(0, self.start_delay - elapsed)
            status_text = f"COUNTDOWN: {remaining:.1f}s - Get ready!"
            cv2.putText(overlay, status_text, (40, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            
        elif self.is_recording:
            # Red recording indicator
            cv2.circle(overlay, (20, 25), 8, (0, 0, 255), -1)
            elapsed = time.time() - self.start_time
            
            # Calculate current FPS if we have enough data
            current_fps = self.actual_fps if self.actual_fps > 0 else 0.0
            if self.frame_index > 0 and elapsed > 0:
                avg_fps = self.frame_index / elapsed
            else:
                avg_fps = 0.0
            
            if self.method == 'auto':
                remaining = max(0, self.duration - elapsed)
                status_text = f"REC {elapsed:.1f}s / {self.duration}s (Auto: {remaining:.1f}s left)"
            else:
                status_text = f"REC {elapsed:.1f}s (Manual: Press 'p' to stop)"
            
            # Add FPS info
            fps_text = f"FPS: {current_fps:.1f} (avg: {avg_fps:.1f}) | Target: {self.fps}"
            cv2.putText(overlay, status_text, (40, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            cv2.putText(overlay, fps_text, (40, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)
        else:
            delay_info = f" (Delay: {self.start_delay}s)" if self.start_delay else " (No delay)"
            status_text = f"READY - Press 's' to start recording{delay_info}"
            cv2.putText(overlay, status_text, (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        
        # Camera info
        camera_text = f"RealSense {self.camera_info.get('name', 'D435')} | SN: {self.camera_info.get('serial', 'Unknown')}"
        if self.record_depth:
            camera_text += " | RGB+Depth"
        else:
            camera_text += " | RGB only"
            
        cv2.putText(overlay, camera_text, (20, 55), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
        
        # Depth info (if available)
        if depth_info and self.record_depth:
            depth_text = f"Depth: Min={depth_info['min']:.2f}m, Max={depth_info['max']:.2f}m, Avg={depth_info['avg']:.2f}m"
            cv2.putText(overlay, depth_text, (20, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (150, 255, 150), 1)
        
        # Instructions
        instructions_y = frame.shape[0] - 60
        cv2.rectangle(overlay, (0, instructions_y), (frame.shape[1], frame.shape[0]), (0, 0, 0), -1)
        
        if self.method == 'auto':
            instruction_text = "Controls: 's'=Start Recording (auto-stop) | 'q'=Quit"
        else:
            instruction_text = "Controls: 's'=Start Recording | 'p'=Stop Recording | 'q'=Quit"
            
        cv2.putText(overlay, instruction_text, (10, instructions_y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.putText(overlay, f"Method: {self.method.upper()} | Label: {self.label} | Videos: {self.video_count}", 
                   (10, instructions_y + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
        
        # Blend overlay with frame
        cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)
        
        return frame
    
    def collect_video_data(self):
        """
        Main function to collect video data with keyboard controls using RealSense D435.
        
        Controls:
        - 's': Start recording
        - 'p': Stop recording (manual mode only)
        - 'q': Quit application
        - 'd': Toggle depth recording (if not currently recording)
        """
        
        # Initialize RealSense
        if not self._initialize_realsense():
            return
        
        print(f"📹 RealSense Video Recorder Initialized")
        print(f"   Camera: {self.camera_info.get('name', 'Unknown')}")
        print(f"   Serial: {self.camera_info.get('serial', 'Unknown')}")
        print(f"   Firmware: {self.camera_info.get('firmware', 'Unknown')}")
        print(f"   Label: {self.label}")
        print(f"   Method: {self.method}")
        print(f"   RGB Resolution: {self.rgb_resolution}")
        if self.record_depth:
            print(f"   Depth Resolution: {self.depth_resolution}")
        print(f"   Output Directory: {self.label_dir}")
        if self.method == 'auto':
            print(f"   Auto Duration: {self.duration}s")
        if self.start_delay:
            print(f"   Start Delay: {self.start_delay}s")
        else:
            print(f"   Start Delay: None (Immediate)")
        print("\n🎯 Ready to record! Focus on the video window and use keyboard controls.")
        
        try:
            while True:
                # Wait for a coherent pair of frames: depth and color
                # Use longer timeout when recording to ensure we get both frames
                # Also use longer timeout when depth is enabled (even if not recording) to ensure stability
                if self.record_depth:
                    timeout_ms = 1000 if self.is_recording else 500
                else:
                    timeout_ms = 500 if self.is_recording else 500
                
                try:
                    frames = self.pipeline.wait_for_frames(timeout_ms=timeout_ms)
                except RuntimeError as e:
                    # Handle timeout or other frame acquisition errors
                    if "didn't arrive" in str(e) or "timeout" in str(e).lower():
                        # Retry on timeout - camera might be busy
                        continue
                    else:
                        # Re-raise other errors
                        raise
                
                # Get RGB frame
                color_frame = frames.get_color_frame()
                if not color_frame:
                    continue
                
                # Convert to numpy arrays
                rgb_image = np.asanyarray(color_frame.get_data())
                
                depth_info = None
                depth_display = None
                depth_frame = None
                depth_data = None
                
                # Process depth if enabled
                if self.record_depth:
                    # Align the depth frame to color frame
                    aligned_frames = self.align.process(frames)
                    depth_frame = aligned_frames.get_depth_frame()
                    
                    if depth_frame:
                        depth_data = np.asanyarray(depth_frame.get_data())
                        depth_display = self._process_depth_frame(depth_frame)
                        
                        # Calculate depth statistics for UI
                        valid_depths = depth_data[depth_data > 0] * self.depth_scale
                        if len(valid_depths) > 0:
                            depth_info = {
                                'min': np.min(valid_depths),
                                'max': np.max(valid_depths), 
                                'avg': np.mean(valid_depths)
                            }
                
                # Check countdown
                if self.countdown_active:
                    self._check_countdown()
                
                # Add UI elements
                display_frame = self._draw_ui(rgb_image.copy(), depth_info)
                
                # Write frames if recording
                if self.is_recording:
                    # Calculate actual FPS
                    current_time = time.time()
                    if self.last_fps_time is None:
                        self.last_fps_time = current_time
                        self.fps_counter = 0
                    else:
                        self.fps_counter += 1
                        elapsed = current_time - self.last_fps_time
                        if elapsed >= 1.0:  # Update FPS every second
                            self.actual_fps = self.fps_counter / elapsed
                            self.fps_counter = 0
                            self.last_fps_time = current_time
                    
                    # When using .bag file, recorder automatically saves all frames
                    # When using RGB video only, write RGB frame
                    if not self.record_depth:
                        # RGB video mode: write RGB frame
                        if self.rgb_writer:
                            self.rgb_writer.write(rgb_image)  # Write original RGB frame without UI
                    # When record_depth=True, .bag recorder handles everything automatically
                    
                    self.frame_index += 1
                    
                    # Auto-stop in auto mode
                    if self.method == 'auto':
                        elapsed = time.time() - self.start_time
                        if elapsed >= self.duration:
                            self._stop_recording()
                
                # Show video with UI
                cv2.imshow(f'RealSense Recorder - {self.label} (RGB)', display_frame)
                
                # Show depth stream if available
                if self.record_depth and depth_display is not None:
                    depth_ui = depth_display.copy()
                    if self.countdown_active:
                        cv2.circle(depth_ui, (20, 20), 8, (0, 255, 255), -1)
                        cv2.putText(depth_ui, "COUNTDOWN", (35, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 2)
                    elif self.is_recording:
                        cv2.circle(depth_ui, (20, 20), 8, (0, 0, 255), -1)
                        cv2.putText(depth_ui, "REC", (35, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
                    cv2.imshow(f'RealSense Recorder - {self.label} (Depth)', depth_ui)
                
                # Handle keyboard input
                key = cv2.waitKey(1) & 0xFF
                
                if key == ord('q'):
                    # Quit application
                    if self.is_recording:
                        self._stop_recording()
                    print("👋 Exiting...")
                    break
                    
                elif key == ord('s'):
                    # Start recording (or countdown)
                    if not self.is_recording and not self.countdown_active:
                        self._start_recording()
                    elif self.countdown_active:
                        print("⚠️ Countdown in progress! Please wait...")
                    else:
                        print("⚠️ Already recording!")
                        
                elif key == ord('p'):
                    # Stop recording (manual mode only)
                    if self.method == 'manual':
                        if self.is_recording:
                            self._stop_recording()
                        else:
                            print("⚠️ Not currently recording!")
                    else:
                        print("⚠️ 'p' key only works in manual mode!")
                
                elif key == ord('d'):
                    # Toggle depth recording (only when not recording)
                    if not self.is_recording:
                        self.record_depth = not self.record_depth
                        print(f"🔄 Depth recording: {'ON' if self.record_depth else 'OFF'}")
                        # Reinitialize pipeline with new settings
                        self.pipeline.stop()
                        if not self._initialize_realsense():
                            break
                    else:
                        print("⚠️ Cannot toggle depth recording while recording!")
                        
        except KeyboardInterrupt:
            print("\n🛑 Interrupted by user")
            
        except Exception as e:
            print(f"❌ Error during recording: {e}")
            
        finally:
            # Clean up
            if self.is_recording:
                self._stop_recording()
            if self.pipeline:
                self.pipeline.stop()
            cv2.destroyAllWindows()
            print(f"✅ Session completed. {self.video_count} video sets saved to: {self.label_dir}")


def collect_video_data_realsense(label, method='auto', duration=5, output_dir='./datasets', fps=30, 
                                rgb_resolution=(640, 480), depth_resolution=(640, 480), 
                                record_depth=True, depth_colormap=True, start_delay=None):
    """
    Convenient function to start RealSense video data collection.
    
    Args:
        label (str): The label for the collected data (used as subdirectory name).
        method (str): Recording method - 'auto' or 'manual'
                     - 'auto': Press 's' to start, auto-stop after duration
                     - 'manual': Press 's' to start, 'p' to stop, 's' for new video
        duration (int): Duration in seconds for auto recording mode.
        output_dir (str): Directory to save the collected data.
        fps (int): Frames per second for video recording.
        rgb_resolution (tuple): RGB camera resolution (width, height).
        depth_resolution (tuple): Depth camera resolution (width, height).
        record_depth (bool): Whether to record depth stream.
        depth_colormap (bool): Whether to apply colormap to depth for visualization.
        start_delay (int or None): Delay in seconds before starting recording after pressing 's'. None = no delay.
    """
    if not REALSENSE_AVAILABLE:
        print("❌ RealSense library not available. Please install with:")
        print("   pip install pyrealsense2")
        return
    
    recorder = RealSenseVideoRecorder(label, method, duration, output_dir, fps, 
                                    rgb_resolution, depth_resolution, record_depth, depth_colormap, start_delay)
    recorder.collect_video_data()


# Example usage
if __name__ == "__main__":
    if not REALSENSE_AVAILABLE:
        print("❌ pyrealsense2 library is required!")
        print("Install with: pip install pyrealsense2")
        exit(1)
    
    # Example 1: Auto mode with RGB + Depth
    # collect_video_data_realsense("hand_gestures", method="auto", duration=10, record_depth=True)
    
    # Example 2: Manual mode with higher resolution
    # collect_video_data_realsense("objects", method="manual", 
    #                            rgb_resolution=(1280, 720), depth_resolution=(1280, 720))
    
    # Interactive example
    print("🎬 RealSense D435 Video Data Collector")
    print("=" * 50)
    
    # Check for RealSense device
    try:
        ctx = rs.context()
        devices = ctx.query_devices()
        if len(devices) == 0:
            print("❌ No RealSense device found! Please connect your D435 and try again.")
            exit(1)
        
        device = devices[0]
        print(f"✅ Found RealSense device: {device.get_info(rs.camera_info.name)}")
        print(f"   Serial Number: {device.get_info(rs.camera_info.serial_number)}")
        
    except Exception as e:
        print(f"❌ Error checking RealSense device: {e}")
        exit(1)
    
    label = input("\nEnter label name (e.g., 'hand_gestures', 'objects'): ").strip()
    if not label:
        label = "default_label"
    
    print("\nSelect recording method:")
    print("1. Auto mode: Press 's' to start, auto-stop after duration")
    print("2. Manual mode: Press 's' to start, 'p' to stop")
    
    choice = input("Enter choice (1 or 2): ").strip()
    
    # Depth recording option
    depth_choice = input("\nRecord depth stream? (y/n, default=y): ").strip().lower()
    record_depth = depth_choice != 'n'
    # Start delay option
    start_delay = None
    delay_choice = input("Set start delay in seconds? (y/n, default=n): ").strip().lower()
    if delay_choice == 'y':
        delay_input = input("Enter start delay in seconds (default 3): ").strip()
        start_delay = int(delay_input) if delay_input.isdigit() else 3
    elif delay_choice == 'n':
        start_delay = None

    rgb_resolution = (1280, 720)
    depth_resolution = (1280, 720)

    if choice == "1":
        duration = input("\nEnter duration in seconds (default 5): ").strip()
        duration = int(duration) if duration.isdigit() else 5
        collect_video_data_realsense(label, method="auto", duration=duration, 
                                   record_depth=record_depth,
                                   rgb_resolution=rgb_resolution,
                                   depth_resolution=depth_resolution,
                                   start_delay=start_delay)
    else:
        collect_video_data_realsense(label, method="manual", 
                                   record_depth=record_depth,
                                rgb_resolution=rgb_resolution,
                                   depth_resolution=depth_resolution,
                                   start_delay=start_delay)