from glob import glob

from setuptools import find_packages, setup

package_name = '{{package_name}}'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        # 在默认 data_files 列表中追加八界模型及启动资源。
        ('share/' + package_name + '/launch', glob('launch/*.launch.py')),
        ('share/' + package_name + '/urdf', glob('urdf/*')),
        ('share/' + package_name + '/meshes', glob('meshes/*')),
        ('share/' + package_name + '/calib', glob('calib/*')),
        ('share/' + package_name + '/rviz', glob('rviz/*')),
        ('share/' + package_name + '/docs', glob('docs/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='{{maintainer}}',
    maintainer_email='{{maintainer_email}}',
    description='Bajie robot model and a virtual arm waving demo',
    license='{{license}}',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            # 可执行名称 = Python 包.模块:入口函数
            'arm_wave = {{package_name}}.wave_node:main',
        ],
    },
)
