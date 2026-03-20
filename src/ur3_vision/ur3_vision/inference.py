import cv2
import numpy as np
import torch
from ultralytics import YOLO
from mmaction.apis import init_recognizer, inference_recognizer
import mmcv # Cần import mmcv để dùng một số hàm nội bộ nếu cần

# ==============================================================================
# 1. CẤU HÌNH HỆ THỐNG
# ==============================================================================
VIDEO_PATH = '/home/kuan/Work_Space/DO AN/datasets/video_test/video000/rgb/video_test_rgb_20260121_094143.mp4'          
OUTPUT_PATH = 'output_hoi_final6.mp4'    
CONFIG_PATH = 'finetune_kaggle.py'      
CHECKPOINT_PATH = 'best_acc_top1_epoch_7.pth' 
CUSTOM_OBJ_MODEL = 'detect_object.pt'   



ACTION_MAP = {
    0: 'pick_up',
    1: 'place_down',
    2: 'steady_holding',
    3: 'retract_after_fill',
    4: 'no_interaction',
    5: 'canceled',
    6: 'present_for_filling',
}

OBJECT_MAP = {
    0: 'Box',
    1: 'Cup',
    2: 'Person',
    3: 'Plate'
}

TARGET_OBJ_IDS = [0, 1, 3] 

DEVICE = 'cuda:0' if torch.cuda.is_available() else 'cpu'

# ==============================================================================
# 2. CÁC HÀM XỬ LÝ LOGIC
# ==============================================================================

def find_main_actor(pose_results, img_center):
    if not pose_results or len(pose_results) == 0 or pose_results[0].boxes is None:
        return None, None

    best_idx = -1
    max_score = -1
    cx, cy = img_center

    for idx, box in enumerate(pose_results[0].boxes):
        x1, y1, x2, y2 = box.xyxy[0].cpu().numpy()
        conf = box.conf[0].item()

        area = (x2 - x1) * (y2 - y1)
        person_cx, person_cy = (x1 + x2)/2, (y1 + y2)/2
        dist_to_center = np.sqrt((person_cx - cx)**2 + (person_cy - cy)**2)
        
        score = (area * conf) / (dist_to_center + 1.0)

        if score > max_score:
            max_score = score
            best_idx = idx

    if best_idx != -1:
        kps = pose_results[0].keypoints.xy[best_idx].cpu().numpy() 
        bbox = pose_results[0].boxes.xyxy[best_idx].cpu().numpy()
        return kps, bbox

    return None, None

def find_closest_object_to_wrist(obj_results, keypoints):
    if not obj_results or len(obj_results[0].boxes) == 0:
        return None

    valid_wrists = []
    if keypoints is not None:
        if np.sum(keypoints[9]) > 0: valid_wrists.append(keypoints[9])   
        if np.sum(keypoints[10]) > 0: valid_wrists.append(keypoints[10]) 

    candidate_objects = []
    for box in obj_results[0].boxes:
        cls_id = int(box.cls[0].item())
        if cls_id in TARGET_OBJ_IDS: 
            candidate_objects.append(box)

    if not candidate_objects:
        return None

    best_obj = None
    min_dist = float('inf')

    if valid_wrists:
        for box in candidate_objects:
            xyxy = box.xyxy[0].cpu().numpy()
            center_x = (xyxy[0] + xyxy[2]) / 2
            center_y = (xyxy[1] + xyxy[3]) / 2
            obj_center = np.array([center_x, center_y])

            dists = [np.linalg.norm(obj_center - w) for w in valid_wrists]
            current_dist = min(dists)

            if current_dist < min_dist:
                min_dist = current_dist
                cls_id = int(box.cls[0].item())
                best_obj = {
                    'box': xyxy,
                    'center': obj_center,
                    'class_id': cls_id,
                    'name': OBJECT_MAP.get(cls_id, 'Unknown'),
                    'score': box.conf[0].item()
                }
    else:
        max_conf = -1
        for box in candidate_objects:
            conf = box.conf[0].item()
            if conf > max_conf:
                max_conf = conf
                xyxy = box.xyxy[0].cpu().numpy()
                cls_id = int(box.cls[0].item())
                best_obj = {
                    'box': xyxy,
                    'center': np.array([(xyxy[0]+xyxy[2])/2, (xyxy[1]+xyxy[3])/2]),
                    'class_id': cls_id,
                    'name': OBJECT_MAP.get(cls_id, 'Unknown'),
                    'score': conf
                }

    return best_obj

# ==============================================================================
# 3. MAIN LOOP
# ==============================================================================
def main():
    print(f"🚀 Khởi động trên: {DEVICE}")
    print("📥 Loading Models...")
    yolo_pose = YOLO('yolov8n-pose.pt')     
    yolo_custom = YOLO(CUSTOM_OBJ_MODEL)    
    action_model = init_recognizer(CONFIG_PATH, CHECKPOINT_PATH, device=DEVICE)

    cap = cv2.VideoCapture(VIDEO_PATH)
    if not cap.isOpened():
        print(f"❌ LỖI: Không thể mở video: {VIDEO_PATH}")
        return

    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    img_center = (width / 2, height / 2)

    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    out = cv2.VideoWriter(OUTPUT_PATH, fourcc, fps, (width, height))

    print(f"🎬 Bắt đầu: {width}x{height} @ {fps} FPS")

    CLIP_LEN = 48
    input_buffer = [] 

    last_action_text = "Buffering..." 
    last_color = (200, 200, 200)

    frame_idx = 0
    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break
        
        # A. Tìm Người
        pose_results = yolo_pose(frame, verbose=False)
        kps_17, human_bbox = find_main_actor(pose_results, img_center)

        current_pose_18 = np.zeros((18, 2)) 
        obj_info = None

        if kps_17 is not None:
            obj_results = yolo_custom(frame, verbose=False, conf=0.4) 
            obj_info = find_closest_object_to_wrist(obj_results, kps_17)

            current_pose_18[:17] = kps_17
            if obj_info is not None:
                current_pose_18[17] = obj_info['center'] 
        
        # D. Action Recognition Logic
        input_buffer.append(current_pose_18)
        if len(input_buffer) > CLIP_LEN:
            input_buffer.pop(0)

        # Logic: Nếu đủ buffer, ta sẽ dự đoán
        if len(input_buffer) == CLIP_LEN:
            # Lấy buffer ra
            input_clip = np.stack(input_buffer)[np.newaxis, ...] 
            
            input_data = {
                'keypoint': input_clip,       
                'total_frames': CLIP_LEN,      
                'img_shape': (height, width),  
                'original_shape': (height, width),
                'start_index': 0,
                'label': -1 
            }
            
            try:
                # --- CHẠY DỰ ĐOÁN ---
                result = inference_recognizer(action_model, input_data)
                
                pred_idx = torch.argmax(result.pred_score).item()
                conf = torch.max(result.pred_score).item()
                
                action_name = ACTION_MAP.get(pred_idx, "Unknown")
                last_action_text = f"{action_name} ({conf:.2f})"
                last_color = (0, 255, 0) # Xanh lá (OK)
                
            except Exception as e:
                # --- NẾU LỖI: IN LỖI LÊN MÀN HÌNH ---
                err_msg = str(e)
                print(f"❌ Error Frame {frame_idx}: {err_msg}") # In ra terminal
                last_action_text = "ERROR: See Console" # In lên hình
                last_color = (0, 0, 255) # Đỏ (Lỗi)

        # Tạo text hiển thị
        object_text = f" -> [{obj_info['name']}]" if obj_info else " -> [None]"
        full_text = f"Action: {last_action_text}{object_text}"

        # E. Visualization
        vis_frame = frame.copy()
        
        hud_x, hud_y = 20, 50
        (tw, th), _ = cv2.getTextSize(full_text, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)
        cv2.rectangle(vis_frame, (hud_x - 10, hud_y - th - 10), (hud_x + tw + 10, hud_y + 10), (0, 0, 0), -1)
        cv2.putText(vis_frame, full_text, (hud_x, hud_y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, last_color, 2)

        if kps_17 is not None:
            x1, y1, x2, y2 = map(int, human_bbox)
            cv2.rectangle(vis_frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
            for kp in kps_17:
                if kp[0] > 0: cv2.circle(vis_frame, (int(kp[0]), int(kp[1])), 3, (255, 0, 255), -1)
            if obj_info is not None:
                ox1, oy1, ox2, oy2 = map(int, obj_info['box'])
                cx, cy = map(int, obj_info['center'])
                cv2.rectangle(vis_frame, (ox1, oy1), (ox2, oy2), (0, 0, 255), 2)
                wrist_pts = [p for p in [kps_17[9], kps_17[10]] if p[0] > 0]
                if wrist_pts:
                    w_dists = [np.linalg.norm(obj_info['center'] - w) for w in wrist_pts]
                    nearest_w = wrist_pts[np.argmin(w_dists)]
                    cv2.line(vis_frame, (int(nearest_w[0]), int(nearest_w[1])), (cx, cy), (0, 255, 255), 2)

        out.write(vis_frame)
        frame_idx += 1
        if frame_idx % 20 == 0: print(f"Processing frame {frame_idx}...")

    cap.release()
    out.release()
    print(f"✅ Đã xong! File: {OUTPUT_PATH}")

if __name__ == '__main__':
    main()