#!/usr/bin/env python3
import json
import os
from collections import deque
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
import rclpy
import torch
from rclpy.node import Node
from std_msgs.msg import Float32, String
from ultralytics import YOLO

from mmaction.apis import inference_recognizer, init_recognizer


ACTION_MAP = {
    0: "pick_up",
    1: "place_down",
    2: "steady_holding",
    3: "retract_after_fill",
    4: "no_interaction",
    5: "canceled",
    6: "present_for_filling",
}

OBJECT_MAP = {
    0: "box",
    1: "cup",
    2: "person",
    3: "plate",
}


class VisionInterfaceNode(Node):
    def __init__(self) -> None:
        super().__init__("vision_interface_node")

        self.declare_parameter("pose_model_path", "models/yolov8n-pose.pt")
        self.declare_parameter("object_model_path", "models/detect_object.pt")
        self.declare_parameter("action_config_path", "ur3_vision/finetune_kaggle.py")
        self.declare_parameter("action_checkpoint_path", "models/best_acc_top1_epoch_7.pth")
        self.declare_parameter("clip_len", 48)
        self.declare_parameter("object_conf_threshold", 0.4)
        self.declare_parameter("publish_conf_threshold", 0.0)
        self.declare_parameter("camera_width", 640)
        self.declare_parameter("camera_height", 480)
        self.declare_parameter("camera_fps", 30)
        self.declare_parameter("depth_window", 2)
        self.declare_parameter("target_object_ids", [0, 1, 3])
        self.declare_parameter("topic_action", "/vision/action")
        self.declare_parameter("topic_object", "/vision/object")
        self.declare_parameter("topic_confidence", "/vision/confidence")
        self.declare_parameter("topic_result_json", "/vision/interaction")

        self.pose_model_path = self._resolve_path(self.get_parameter("pose_model_path").value)
        self.object_model_path = self._resolve_path(self.get_parameter("object_model_path").value)
        self.action_config_path = self._resolve_path(self.get_parameter("action_config_path").value)
        self.action_checkpoint_path = self._resolve_path(self.get_parameter("action_checkpoint_path").value)
        self.clip_len = int(self.get_parameter("clip_len").value)
        self.object_conf_threshold = float(self.get_parameter("object_conf_threshold").value)
        self.publish_conf_threshold = float(self.get_parameter("publish_conf_threshold").value)
        self.target_object_ids = [int(v) for v in self.get_parameter("target_object_ids").value]
        self.camera_width = int(self.get_parameter("camera_width").value)
        self.camera_height = int(self.get_parameter("camera_height").value)
        self.camera_fps = int(self.get_parameter("camera_fps").value)
        self.depth_window = int(self.get_parameter("depth_window").value)

        self.pub_action = self.create_publisher(String, self.get_parameter("topic_action").value, 10)
        self.pub_object = self.create_publisher(String, self.get_parameter("topic_object").value, 10)
        self.pub_conf = self.create_publisher(Float32, self.get_parameter("topic_confidence").value, 10)
        self.pub_result = self.create_publisher(String, self.get_parameter("topic_result_json").value, 10)

        self.device = "cuda:0" if torch.cuda.is_available() else "cpu"
        self.get_logger().info(f"Using device: {self.device}")

        self.yolo_pose = YOLO(self.pose_model_path)
        self.yolo_object = YOLO(self.object_model_path)
        self.action_model = init_recognizer(self.action_config_path, self.action_checkpoint_path, device=self.device)

        self.buffer = deque(maxlen=self.clip_len)
        self.last_action = "no_interaction"
        self.last_object = "none"
        self.last_conf = 0.0
        self.frame_idx = 0

        self._init_realsense()
        self.timer = self.create_timer(1.0 / max(1, self.camera_fps), self._process_frame)
        self.get_logger().info("Vision interface node is running.")

    def _resolve_path(self, path_value: str) -> str:
        if os.path.isabs(path_value):
            return path_value
        package_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidate = os.path.join(package_root, path_value)
        if os.path.exists(candidate):
            return candidate
        return path_value

    def _init_realsense(self) -> None:
        try:
            import pyrealsense2 as rs
        except ImportError as exc:
            raise RuntimeError("pyrealsense2 is not installed. Please install librealsense python bindings.") from exc

        self.rs = rs
        self.pipeline = rs.pipeline()
        self.config = rs.config()
        self.config.enable_stream(
            rs.stream.color,
            self.camera_width,
            self.camera_height,
            rs.format.bgr8,
            self.camera_fps,
        )
        self.config.enable_stream(
            rs.stream.depth,
            self.camera_width,
            self.camera_height,
            rs.format.z16,
            self.camera_fps,
        )

        profile = self.pipeline.start(self.config)
        self.align = rs.align(rs.stream.color)
        color_profile = profile.get_stream(rs.stream.color).as_video_stream_profile()
        self.color_intrinsics = color_profile.get_intrinsics()
        self.depth_scale = profile.get_device().first_depth_sensor().get_depth_scale()
        self.get_logger().info(
            f"Started RealSense D435i color+depth: {self.camera_width}x{self.camera_height}@{self.camera_fps}"
        )

    def _find_main_actor(self, pose_results, img_center: Tuple[float, float]):
        if not pose_results or len(pose_results) == 0 or pose_results[0].boxes is None:
            return None, None

        cx, cy = img_center
        best_idx = -1
        best_score = -1.0

        for idx, box in enumerate(pose_results[0].boxes):
            x1, y1, x2, y2 = box.xyxy[0].cpu().numpy()
            conf = float(box.conf[0].item())
            area = max(1.0, (x2 - x1) * (y2 - y1))
            pcx = (x1 + x2) / 2.0
            pcy = (y1 + y2) / 2.0
            dist = float(np.hypot(pcx - cx, pcy - cy))
            score = (area * conf) / (dist + 1.0)

            if score > best_score:
                best_score = score
                best_idx = idx

        if best_idx < 0:
            return None, None

        keypoints = pose_results[0].keypoints.xy[best_idx].cpu().numpy()
        bbox = pose_results[0].boxes.xyxy[best_idx].cpu().numpy()
        return keypoints, bbox

    def _pixel_to_point_3d(self, px: np.ndarray, depth_img: np.ndarray) -> Optional[np.ndarray]:
        x = int(round(float(px[0])))
        y = int(round(float(px[1])))
        if x < 0 or y < 0 or x >= depth_img.shape[1] or y >= depth_img.shape[0]:
            return None

        w = max(0, self.depth_window)
        x0, x1 = max(0, x - w), min(depth_img.shape[1], x + w + 1)
        y0, y1 = max(0, y - w), min(depth_img.shape[0], y + w + 1)
        patch = depth_img[y0:y1, x0:x1].astype(np.float32) * self.depth_scale
        valid = patch[patch > 0.0]
        if valid.size == 0:
            return None

        z = float(np.median(valid))
        point = self.rs.rs2_deproject_pixel_to_point(self.color_intrinsics, [float(x), float(y)], z)
        return np.array(point, dtype=np.float32)

    def _collect_wrist_points(self, keypoints: Optional[np.ndarray], depth_img: np.ndarray) -> Tuple[List[np.ndarray], List[np.ndarray]]:
        wrist_pixels: List[np.ndarray] = []
        wrist_points_3d: List[np.ndarray] = []
        if keypoints is None:
            return wrist_pixels, wrist_points_3d

        for idx in (9, 10):
            if np.sum(keypoints[idx]) <= 0:
                continue
            pxy = np.array(keypoints[idx], dtype=np.float32)
            wrist_pixels.append(pxy)
            p3d = self._pixel_to_point_3d(pxy, depth_img)
            if p3d is not None:
                wrist_points_3d.append(p3d)

        return wrist_pixels, wrist_points_3d

    def _find_closest_object_to_wrist(
        self, obj_results, keypoints: Optional[np.ndarray], depth_img: np.ndarray
    ) -> Optional[Dict]:
        if not obj_results or obj_results[0].boxes is None or len(obj_results[0].boxes) == 0:
            return None

        wrist_pixels, wrist_points_3d = self._collect_wrist_points(keypoints, depth_img)

        candidates = []
        for box in obj_results[0].boxes:
            cls_id = int(box.cls[0].item())
            if cls_id in self.target_object_ids:
                candidates.append(box)
        if not candidates:
            return None

        best = None
        best_score = float("inf")
        if wrist_pixels:
            for box in candidates:
                xyxy = box.xyxy[0].cpu().numpy()
                center = np.array([(xyxy[0] + xyxy[2]) / 2, (xyxy[1] + xyxy[3]) / 2], dtype=np.float32)
                center_3d = self._pixel_to_point_3d(center, depth_img)

                if center_3d is not None and wrist_points_3d:
                    dist = min(float(np.linalg.norm(center_3d - wrist_3d)) for wrist_3d in wrist_points_3d)
                    score = dist
                else:
                    dist_2d = min(float(np.linalg.norm(center - wrist_px)) for wrist_px in wrist_pixels)
                    score = dist_2d

                if score < best_score:
                    cls_id = int(box.cls[0].item())
                    best_score = score
                    best = {
                        "name": OBJECT_MAP.get(cls_id, "unknown"),
                        "class_id": cls_id,
                        "score": float(box.conf[0].item()),
                        "center": center,
                        "center_3d": center_3d,
                    }
        else:
            max_conf = -1.0
            for box in candidates:
                conf = float(box.conf[0].item())
                if conf > max_conf:
                    cls_id = int(box.cls[0].item())
                    xyxy = box.xyxy[0].cpu().numpy()
                    max_conf = conf
                    best = {
                        "name": OBJECT_MAP.get(cls_id, "unknown"),
                        "class_id": cls_id,
                        "score": conf,
                        "center": np.array([(xyxy[0] + xyxy[2]) / 2, (xyxy[1] + xyxy[3]) / 2], dtype=np.float32),
                        "center_3d": None,
                    }
        return best

    def _process_frame(self) -> None:
        frames = self.pipeline.wait_for_frames()
        aligned_frames = self.align.process(frames)
        color_frame = aligned_frames.get_color_frame()
        depth_frame = aligned_frames.get_depth_frame()
        if not color_frame or not depth_frame:
            return

        frame = np.asanyarray(color_frame.get_data())
        depth_image = np.asanyarray(depth_frame.get_data())
        height, width = frame.shape[:2]
        img_center = (width / 2.0, height / 2.0)

        pose_results = self.yolo_pose(frame, verbose=False)
        kps_17, _ = self._find_main_actor(pose_results, img_center)

        current_pose_18 = np.zeros((18, 2), dtype=np.float32)
        object_name = "none"
        object_conf = 0.0

        if kps_17 is not None:
            obj_results = self.yolo_object(frame, verbose=False, conf=self.object_conf_threshold)
            obj_info = self._find_closest_object_to_wrist(obj_results, kps_17, depth_image)
            current_pose_18[:17] = kps_17
            if obj_info is not None:
                current_pose_18[17] = obj_info["center"]
                object_name = obj_info["name"]
                object_conf = float(obj_info["score"])

        self.buffer.append(current_pose_18)

        if len(self.buffer) == self.clip_len:
            input_clip = np.stack(self.buffer)[np.newaxis, ...]
            input_data = {
                "keypoint": input_clip,
                "total_frames": self.clip_len,
                "img_shape": (height, width),
                "original_shape": (height, width),
                "start_index": 0,
                "label": -1,
            }
            try:
                result = inference_recognizer(self.action_model, input_data)
                pred_idx = int(torch.argmax(result.pred_score).item())
                action_conf = float(torch.max(result.pred_score).item())
                action_name = ACTION_MAP.get(pred_idx, "unknown")
            except Exception as err:  # noqa: BLE001
                self.get_logger().warn(f"inference error: {err}")
                action_name = "no_interaction"
                action_conf = 0.0
        else:
            action_name = self.last_action
            action_conf = self.last_conf

        combined_conf = min(action_conf, object_conf) if object_name != "none" else action_conf

        if combined_conf >= self.publish_conf_threshold:
            self.last_action = action_name
            self.last_object = object_name
            self.last_conf = combined_conf
            self._publish(action_name, object_name, combined_conf)

        self.frame_idx += 1
        if self.frame_idx % 30 == 0:
            self.get_logger().info(
                f"pred action={self.last_action}, object={self.last_object}, conf={self.last_conf:.3f}"
            )

    def _publish(self, action: str, obj: str, confidence: float) -> None:
        action_msg = String()
        action_msg.data = action
        self.pub_action.publish(action_msg)

        object_msg = String()
        object_msg.data = obj
        self.pub_object.publish(object_msg)

        conf_msg = Float32()
        conf_msg.data = float(confidence)
        self.pub_conf.publish(conf_msg)

        payload = {
            "action": action,
            "object": obj,
            "confidence": float(confidence),
        }
        json_msg = String()
        json_msg.data = json.dumps(payload)
        self.pub_result.publish(json_msg)

    def destroy_node(self) -> bool:
        if hasattr(self, "pipeline"):
            self.pipeline.stop()
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = VisionInterfaceNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
