from moveit_configs_utils import MoveItConfigsBuilder
from moveit_configs_utils.launches import generate_move_group_launch
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import SetParameter, SetRemap


def generate_launch_description():
    moveit_config = MoveItConfigsBuilder("ur3e_robotiq_moveit", package_name="ur3_moveit_config").to_moveit_configs()
    ld = generate_move_group_launch(moveit_config)
    use_sim_time = LaunchConfiguration("use_sim_time")
    ld.entities.insert(0, DeclareLaunchArgument("use_sim_time", default_value="true"))
    ld.entities.insert(1, SetParameter(name="use_sim_time", value=use_sim_time))
    # Webots publishes under /ur3e/joint_states, while MoveIt expects /joint_states by default.
    ld.entities.insert(2, SetRemap(src="/joint_states", dst="/ur3e/joint_states"))
    return ld
