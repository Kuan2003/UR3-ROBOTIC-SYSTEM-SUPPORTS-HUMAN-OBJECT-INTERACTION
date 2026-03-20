import os
import launch
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, TimerAction
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory
from webots_ros2_driver.webots_launcher import WebotsLauncher
from webots_ros2_driver.webots_controller import WebotsController


def generate_launch_description():
    package_dir = get_package_share_directory('ur3_webots')
    use_gui = LaunchConfiguration('use_gui')
    sim_webots = LaunchConfiguration('sim_webots')

    # 1. Duong dan file world, xacro va controller params
    world = os.path.join(package_dir, 'worlds', 'ur3e_sim.wbt')
    xacro_path = os.path.join(package_dir, 'urdf', 'ur3_robotiq_webots.urdf.xacro')
    ros2_control_params = os.path.join(package_dir, 'config', 'ur3e_controller.yaml')
    robot_description = xacro_path

    # 2. Khoi dong Webots voi ros2_supervisor
    webots = WebotsLauncher(
        world=world,
        gui=use_gui,
        ros2_supervisor=True
    )

    # 3. WebotsController - ket noi robot 'ur3e' trong Webots voi ROS 2
    ur3e_driver = WebotsController(
        robot_name='ur3e',
        namespace='ur3e',
        parameters=[
            {'robot_description': robot_description},
            {'use_sim_time': True},
            {'set_robot_state_publisher': True},
            ros2_control_params
        ],
        output='screen',
    )

    # 4. Bộ điều khiển (Controller Spawners)
    controller_manager_timeout = ['--controller-manager-timeout', '100']

    joint_state_broadcaster_spawner = Node(
        package='controller_manager',
        executable='spawner',
        output='screen',
        arguments=['ur3e_joint_state_broadcaster', '-c', 'ur3e/controller_manager'] + controller_manager_timeout,
    )

    trajectory_controller_spawner = Node(
        package='controller_manager',
        executable='spawner',
        output='screen',
        arguments=['ur3e_joint_trajectory_controller', '-c', 'ur3e/controller_manager'] + controller_manager_timeout,
    )

    gripper_controller_spawner = Node(
        package='controller_manager',
        executable='spawner',
        output='screen',
        arguments=['ur3e_gripper_controller', '-c', 'ur3e/controller_manager'] + controller_manager_timeout,
    )

    # 5. Gửi home position sau khi trajectory controller thực sự ACTIVE.
    #    Tránh bị reject goal khi launch chậm.
    home_goal_yaml = (
        '{'
        'trajectory: {'
        '  joint_names: ['
        '    "shoulder_pan_joint",'
        '    "shoulder_lift_joint",'
        '    "elbow_joint",'
        '    "wrist_1_joint",'
        '    "wrist_2_joint",'
        '    "wrist_3_joint"'
        '  ],'
        '  points: [{'
        '    positions: [0.0, -1.57, 0.0, -1.57, 0.0, 0.0],'
        '    time_from_start: {sec: 3, nanosec: 0}'
        '  }]'
        '}'
        '}'
    )

    wait_and_send_home_cmd = (
        "for i in $(seq 1 120); do "
        "if ros2 control list_controllers -c /ur3e/controller_manager 2>/dev/null | "
        "grep -q 'ur3e_joint_trajectory_controller.*active'; then "
        f"ros2 action send_goal /ur3e/ur3e_joint_trajectory_controller/follow_joint_trajectory "
        f"control_msgs/action/FollowJointTrajectory '{home_goal_yaml}'; "
        "exit 0; "
        "fi; "
        "sleep 1; "
        "done; "
        "echo '[WARN] ur3e_joint_trajectory_controller did not become active in time.'"
    )

    move_to_home = TimerAction(
        period=2.0,
        condition=IfCondition(sim_webots),
        actions=[
            launch.actions.ExecuteProcess(
                cmd=['bash', '-lc', wait_and_send_home_cmd],
                output='screen',
            )
        ]
    )

    return LaunchDescription([
        DeclareLaunchArgument('use_gui', default_value='true'),
        DeclareLaunchArgument('sim_webots', default_value='true'),
        webots,
        webots._supervisor,   # Ros2Supervisor node
        ur3e_driver,
        joint_state_broadcaster_spawner,
        trajectory_controller_spawner,
        gripper_controller_spawner,
        move_to_home,
        # Tắt toàn bộ khi Webots đóng
        launch.actions.RegisterEventHandler(
            event_handler=launch.event_handlers.OnProcessExit(
                target_action=webots,
                on_exit=[launch.actions.EmitEvent(event=launch.events.Shutdown())],
            )
        )
    ])
