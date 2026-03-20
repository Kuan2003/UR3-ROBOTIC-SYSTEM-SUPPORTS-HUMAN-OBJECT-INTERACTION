from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, EmitEvent, RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.substitutions import Command, LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare
from webots_ros2_driver.webots_launcher import WebotsLauncher
from webots_ros2_driver.webots_controller import WebotsController


def generate_launch_description():
    use_gui = LaunchConfiguration('use_gui')
    world = LaunchConfiguration('world')
    robot_name = LaunchConfiguration('robot_name')
    sim_webots = LaunchConfiguration('sim_webots')
    use_fake_hardware = LaunchConfiguration('use_fake_hardware')

    xacro_file = PathJoinSubstitution([
        FindPackageShare('ur3_webots'),
        'urdf',
        'ur3_robotiq_webots.urdf.xacro'
    ])

    world_default = PathJoinSubstitution([
        FindPackageShare('ur3_webots'),
        'worlds',
        'ur3e_sim.wbt'
    ])

    robot_description = Command([
        'xacro ', xacro_file,
        ' sim_webots:=', sim_webots,
        ' use_fake_hardware:=', use_fake_hardware,
    ])

    webots = WebotsLauncher(
        world=world,
        gui=use_gui,
        ros2_supervisor=False,
    )

    webots_controller = WebotsController(
        robot_name=robot_name,
        parameters=[
            {'robot_description': robot_description},
            {'use_sim_time': True},
        ],
        output='screen',
    )

    return LaunchDescription([
        DeclareLaunchArgument('use_gui', default_value='true'),
        DeclareLaunchArgument('world', default_value=world_default),
        DeclareLaunchArgument('robot_name', default_value='ur3e'),
        DeclareLaunchArgument('sim_webots', default_value='true'),
        DeclareLaunchArgument('use_fake_hardware', default_value='false'),

        Node(
            package='robot_state_publisher',
            executable='robot_state_publisher',
            output='screen',
            parameters=[
                {'robot_description': robot_description},
                {'use_sim_time': True},
            ]
        ),
        webots,
        webots_controller,
        RegisterEventHandler(
            OnProcessExit(
                target_action=webots,
                on_exit=[EmitEvent(event=Shutdown())],
            )
        ),
    ])
