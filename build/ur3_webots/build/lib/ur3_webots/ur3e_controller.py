import rclpy
import threading
import time
from std_msgs.msg import Float64MultiArray
from ur3_webots.follow_joint_trajectory_client import FollowJointTrajectoryClient

# Quỹ đạo 6 khớp cánh tay UR3e
GOAL = {
    'joint_names': [
        'shoulder_pan_joint', 'shoulder_lift_joint', 'elbow_joint',
        'wrist_1_joint', 'wrist_2_joint', 'wrist_3_joint'
    ],
    'points': [
        # 1. Trạng thái Home (gripper mở)
        {
            'positions': [0.0, -1.57, 0.0, -1.57, 0.0, 0.0],
            'time_from_start': {'sec': 2, 'nanosec': 0}
        },
        # 2. Di chuyển đến vị trí gắp
        {
            'positions': [0.1, -1.2, 1.5, -1.8, 1.57, 0.0],
            'time_from_start': {'sec': 6, 'nanosec': 0}
        },
        # 3. Nhấc vật lên
        {
            'positions': [0.1, -1.5, 1.0, -1.8, 1.57, 0.0],
            'time_from_start': {'sec': 9, 'nanosec': 0}
        }
    ]
}

# Gia tri gripper (rad): 0.0001 = mo, 0.8 = dong
GRIPPER_OPEN   = 0.0001
GRIPPER_CLOSED = 0.5


def main(args=None):
    rclpy.init(args=args)

    # Node phu de publish gripper command cho forward_command_controller
    helper_node = rclpy.create_node('ur3e_controller_helper')
    gripper_pub = helper_node.create_publisher(
        Float64MultiArray,
        '/ur3e/ur3e_gripper_controller/commands',
        1,
    )

    # Client gửi trajectory arm
    arm_client = FollowJointTrajectoryClient(
        'ur3e_script_executor',
        '/ur3e/ur3e_joint_trajectory_controller'
    )

    # --- Bước 1: Mở gripper trước ---
    helper_node.get_logger().info('Mở gripper...')
    msg = Float64MultiArray()
    msg.data = [GRIPPER_OPEN]
    # Spin vài lần để đảm bảo message được gửi đi
    for _ in range(5):
        gripper_pub.publish(msg)
        rclpy.spin_once(helper_node, timeout_sec=0.2)

    # --- Bước 2: Đóng gripper sau 7s (khi arm đến vị trí gắp) ---
    def close_gripper():
        time.sleep(7.0)
        close_msg = Float64MultiArray()
        close_msg.data = [GRIPPER_CLOSED]
        for _ in range(5):
            gripper_pub.publish(close_msg)
            rclpy.spin_once(helper_node, timeout_sec=0.1)
        helper_node.get_logger().info(f'Đóng gripper = {GRIPPER_CLOSED} rad')

    t = threading.Thread(target=close_gripper, daemon=True)
    t.start()

    # --- Bước 3: Gửi trajectory arm ---
    arm_client.get_logger().info('Bắt đầu thực thi quỹ đạo...')
    arm_client.send_goal(GOAL)
    rclpy.spin(arm_client)


if __name__ == '__main__':
    main()
