# ur3_webots

Package mo phong UR3 + Robotiq 2F-85 trong Webots.
Package nay duoc cau hinh theo kieu `ament_python`.

## 1) Build package

```bash
cd /home/kuan/Work_Space/ros_ur
colcon build --packages-select ur3_webots
source install/setup.bash
```

## 2) Kiem tra file robot description

```bash
ros2 run xacro xacro \
  /home/kuan/Work_Space/ros_ur/src/ur3_webots/urdf/ur3_robotiq_webots.urdf.xacro \
  > /tmp/ur3_robotiq.urdf
```

## 3) Chay launch (mo Webots + robot_state_publisher)

```bash
ros2 launch ur3_webots sim_ur3_robotiq.launch.py
```

Launch nay su dung `webots_ros2_driver` + `WebotsController` (khong mo Webots bang `ExecuteProcess` thu cong).

## 3.1) Launch co spawn controller (khuyen dung)

```bash
ros2 launch ur3_webots robot_launch.py
```

## 4) Chuyen doi simulation / real hardware bang `sim_webots`

- Che do Webots simulation:

```bash
ros2 launch ur3_webots sim_ur3_robotiq.launch.py sim_webots:=true use_fake_hardware:=false
```

- Che do fake hardware (khong can robot that):

```bash
ros2 launch ur3_webots sim_ur3_robotiq.launch.py sim_webots:=false use_fake_hardware:=true
```

- Che do robot that:

```bash
ros2 launch ur3_webots sim_ur3_robotiq.launch.py sim_webots:=false use_fake_hardware:=false
```

## Cau truc package

- `urdf/ur3_robotiq_webots.urdf.xacro`: model UR3 + adapter + Robotiq
- `worlds/ur3_robotiq_empty.wbt`: world Webots mac dinh
- `launch/sim_ur3_robotiq.launch.py`: launch mo phong co ban

## Chay node Python

```bash
ros2 run ur3_webots ur3e_controller
```

## Ghi chu

- Launch nay la khung khoi tao package va robot description.
- Neu ban muon dieu khien dong hoc/dong luc truc tiep trong Webots qua ROS 2 controllers, minh co the giup ban bo sung tiep `webots_ros2_driver` va controller stack.
