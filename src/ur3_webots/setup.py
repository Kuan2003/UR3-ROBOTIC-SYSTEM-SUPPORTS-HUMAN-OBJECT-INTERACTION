from glob import glob
from setuptools import setup

package_name = 'ur3_webots'

setup(
    name=package_name,
    version='0.0.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', [f'resource/{package_name}']),
        (f'share/{package_name}', ['package.xml', 'README.md']),
        (f'share/{package_name}/launch', glob('launch/*.py')),
        (f'share/{package_name}/config', glob('config/*.yaml')),
        (f'share/{package_name}/srdf', glob('srdf/*.srdf')),
        (f'share/{package_name}/urdf', glob('urdf/*')),
        (f'share/{package_name}/worlds', glob('worlds/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='kuan',
    maintainer_email='quandaica03@gmail.com',
    description='UR3 + Robotiq gripper simulation package for Webots',
    license='MIT',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'ur3e_controller = ur3_webots.ur3e_controller:main',
        ],
    },
)
