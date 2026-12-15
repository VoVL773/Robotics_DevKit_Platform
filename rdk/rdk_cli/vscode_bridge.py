"""VS Code 的固定 JSON 操作：复用工程生成，节点改动只返回预览。"""
import ast
from dataclasses import asdict
import json
import keyword
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ET

from rdk_cli import inspection, template_store as store
from rdk_cli.project_service import ProjectRequest, create_project, prepare_project


IGNORED = {'.git', '.venv', 'node_modules', '__pycache__', 'build', 'install', 'log'}


def workspace_root(value):
    root = Path(value).expanduser().resolve()
    if not root.is_dir():
        raise ValueError('工作空间目录不存在。')
    return root.parent if root.name == 'src' else root


def package_info(path):
    root = ET.parse(path / 'package.xml').getroot()
    build_type = root.findtext('export/build_type') or 'ament_cmake'
    return {'name': root.findtext('name'), 'path': str(path), 'build_type': build_type,
            'description': root.findtext('description') or ''}


def packages(value):
    """仅发现源码包，不执行 setup.py，也不进入构建产物和嵌套包。"""
    root = workspace_root(value)
    found = []
    for directory, folders, files in os.walk(root, followlinks=False):
        path = Path(directory)
        folders[:] = sorted(f for f in folders if f not in IGNORED
                            and not f.startswith('.') and not (path / f).is_symlink())
        if 'COLCON_IGNORE' in files or 'template.json' in files:
            folders[:] = []
            continue
        if 'package.xml' in files:
            try:
                found.append(package_info(path))
            except (ET.ParseError, OSError) as error:
                raise ValueError(f'无法读取 {path}/package.xml：{error}') from error
            folders[:] = []
    return sorted(found, key=lambda item: item['name'] or '')


def load_environment(distro, workspace=None, domain=None):
    if distro not in {'humble', 'jazzy'}:
        raise ValueError('请选择 Humble 或 Jazzy。')
    base = Path('/opt/ros') / distro / 'setup.bash'
    if not base.is_file():
        raise ValueError(f'当前扩展宿主未安装 ROS 2 {distro}。远程开发时请在远端安装扩展与 ROS。')
    overlay = workspace_root(workspace) / 'install/local_setup.bash' if workspace else None
    script = 'set -e\nsource "$1" >/dev/null\nif [ -f "$2" ]; then\n  source "$2" >/dev/null\nfi\nenv -0'
    result = subprocess.run(['bash', '--noprofile', '--norc', '-c', script,
                             'rdk-environment', str(base), str(overlay or '')],
                            capture_output=True, check=True, timeout=20)
    for entry in result.stdout.split(b'\0'):
        name, separator, value = entry.partition(b'=')
        if separator:
            os.environ[os.fsdecode(name)] = os.fsdecode(value)
    if domain is not None:
        if type(domain) is not int or not 0 <= domain <= 232:
            raise ValueError('ROS Domain ID 必须是 0～232 的整数。')
        os.environ['ROS_DOMAIN_ID'] = str(domain)


def _dependency_edit(text, dependency):
    root = ET.fromstring(text)
    if any(child.text == dependency and child.tag == 'depend' for child in root):
        return text
    # 原生包没有拆分的依赖；自定义包已有拆分依赖时只补缺少的部分。
    tags = {child.tag for child in root if child.text == dependency}
    if tags & {'build_depend', 'exec_depend', 'build_export_depend'}:
        missing = [tag for tag in ('build_depend', 'exec_depend') if tag not in tags]
        lines = ''.join(f'  <{tag}>{dependency}</{tag}>\n' for tag in missing)
    else:
        lines = f'  <depend>{dependency}</depend>\n'
    marker = '  <export>' if '  <export>' in text else '</package>'
    return text.replace(marker, lines + '\n' + marker, 1) if lines else text


def _offset(text, lineno, column):
    lines = text.splitlines(keepends=True)
    return sum(map(len, lines[:lineno - 1])) + len(lines[lineno - 1].encode()[:column].decode())


def register_python(text, package, name, module=None):
    """只定位静态 console_scripts 列表，保留 setup.py 其余内容和注释。"""
    target = f"{module or package + chr(46) + name}:main"
    tree = ast.parse(text)
    scripts = None
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == 'entry_points' and isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values):
                if isinstance(key, ast.Constant) and key.value == 'console_scripts' and isinstance(value, ast.List):
                    scripts = value
    if scripts is None:
        raise ValueError('setup.py 未使用静态 entry_points/console_scripts 列表，第一版不会自动改写自定义打包逻辑。')
    for item in scripts.elts:
        if not isinstance(item, ast.Constant) or not isinstance(item.value, str):
            raise ValueError('console_scripts 包含动态表达式，请先整理成原生字符串列表。')
        if item.value.split('=', 1)[0].strip() == name:
            if item.value.split('=', 1)[1].strip() == target:
                return text
            raise ValueError(f'节点入口 {name} 已指向其他文件，请换一个入口名称。')
    closing = _offset(text, scripts.end_lineno, scripts.end_col_offset) - 1
    if scripts.elts:
        last = scripts.elts[-1]
        end = _offset(text, last.end_lineno, last.end_col_offset)
        tail = '\n'.join(line.split('#', 1)[0] for line in text[end:closing].splitlines())
        if ',' not in tail:
            text = text[:end] + ',' + text[end:]
            closing += 1
    line_start = text.rfind('\n', 0, closing) + 1
    prefix = text[line_start:closing]
    entry = repr(f'{name} = {target}') + ','
    if not prefix.strip():
        addition = prefix + '    ' + entry + '\n'
        updated = text[:line_start] + addition + text[line_start:]
    else:
        indent = re.match(r'\s*', text[line_start:]).group().replace('\n', '')
        updated = text[:closing] + '\n' + indent + '    ' + entry + '\n' + indent + text[closing:]
    ast.parse(updated)
    return updated


def plan_node(package_path, name):
    path = Path(package_path).resolve()
    if not re.fullmatch(r'[a-z][a-z0-9_]*', name) or keyword.iskeyword(name) or name in store.CPP_KEYWORDS:
        raise ValueError('节点名须以小写字母开头，只含小写字母、数字、下划线，不能使用关键字。')
    info = package_info(path)
    package = info['name']
    if not package or not re.fullmatch(r'[a-z][a-z0-9_]*', package):
        raise ValueError('package.xml 中的包名不合法。')
    changes = []

    def change(relative, after, create=False):
        target = path / relative
        if target.is_symlink() or not target.resolve().is_relative_to(path):
            raise ValueError(f'拒绝修改包目录之外的文件：{relative}')
        if create and target.exists():
            raise ValueError(f'{relative} 已存在，不会覆盖。')
        before = None if create else target.read_text(encoding='utf-8')
        if before != after:
            changes.append({'path': str(target), 'before': before, 'after': after})

    if info['build_type'] == 'ament_python':
        if not (path / package / '__init__.py').is_file():
            raise ValueError('未找到原生 Python 包目录及 __init__.py；第一版仅支持标准 ament_python 结构。')
        code = f'''"""ROS 2 node: {name}."""
import rclpy
from rclpy.node import Node


class {''.join(part.capitalize() for part in name.split('_'))}(Node):
    """Node skeleton ready for your publishers, subscriptions and timers."""

    def __init__(self):
        super().__init__('{name}')
        self.get_logger().info('{name} started')
        # Add publishers, subscriptions and timers here.


def main(args=None):
    rclpy.init(args=args)
    node = {''.join(part.capitalize() for part in name.split('_'))}()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
'''
        change(f'{package}/{name}.py', code, create=True)
        change('setup.py', register_python((path / 'setup.py').read_text(), package, name))
        dependency = 'rclpy'
    elif info['build_type'] == 'ament_cmake':
        text = (path / 'CMakeLists.txt').read_text()
        if re.search(r'\b(?:rosidl_generate_interfaces|ament_python_install_package)\s*\(', text):
            raise ValueError('这是接口包或混合包，请选择普通 C++ 节点包。')
        if re.search(r'\badd_executable\s*\(\s*' + re.escape(name) + r'(?=\s|\))', text):
            raise ValueError(f'CMake 目标 {name} 已存在。')
        marker = re.search(r'^\s*if\(BUILD_TESTING\)|^\s*ament_package\(\)', text, re.M)
        if not marker:
            raise ValueError('未找到原生 ament_package()，无法安全插入构建目标。')
        block = '' if re.search(r'\bfind_package\s*\(\s*rclcpp\b', text) else 'find_package(rclcpp REQUIRED)\n\n'
        block += (f'# RDP node: {name}\nadd_executable({name} src/{name}.cpp)\n'
                  f'target_compile_features({name} PUBLIC cxx_std_17)\n'
                  f'ament_target_dependencies({name} rclcpp)\n'
                  f'install(TARGETS {name} DESTINATION lib/${{PROJECT_NAME}})\n\n')
        code = f'''#include <memory>

#include "rclcpp/rclcpp.hpp"

int main(int argc, char ** argv)
{{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("{name}");
  RCLCPP_INFO(node->get_logger(), "{name} started");
  // Add publishers, subscriptions and timers here.
  rclcpp::spin(node);
  rclcpp::shutdown();
  return 0;
}}
'''
        change(f'src/{name}.cpp', code, create=True)
        change('CMakeLists.txt', text[:marker.start()] + '\n' + block + text[marker.start():])
        dependency = 'rclcpp'
    else:
        raise ValueError('第一版支持 ament_python 和 ament_cmake 节点包。')
    change('package.xml', _dependency_edit((path / 'package.xml').read_text(), dependency))
    return {'package': info, 'name': name, 'changes': changes}


def analyze_python(package_path, source_path, known_packages=()):
    """只分析 AST，不导入或执行用户节点。"""
    root = Path(package_path).resolve()
    info = package_info(root)
    if info['build_type'] != 'ament_python':
        raise ValueError('注册已有 Python 文件目前支持标准 ament_python 软件包。')
    source = Path(source_path).resolve()
    module_root = root / info['name']
    if source.suffix != '.py' or not source.is_relative_to(module_root):
        raise ValueError(f'请选择 {module_root} 内的 Python 节点文件。')
    relative = source.relative_to(root).with_suffix('')
    if any(not part.isidentifier() or keyword.iskeyword(part) for part in relative.parts) or source.stem == '__init__':
        raise ValueError('文件路径不能作为 Python 模块导入。')
    parent = source.parent
    while parent != root:
        if not (parent / '__init__.py').is_file():
            raise ValueError(f'{parent} 缺少 __init__.py，无法按标准 Python 包注册。')
        parent = parent.parent
    text = source.read_text(encoding='utf-8')
    tree = ast.parse(text)
    imports = {}
    imported = set()
    dependencies = set()
    unresolved = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                imports[item.asname or item.name.split('.')[0]] = item.name if item.asname else item.name.split('.')[0]
                imported.add(item.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module)
            for item in node.names:
                imports[item.asname or item.name] = node.module + '.' + item.name
    def qualified(node):
        if isinstance(node, ast.Name):
            return imports.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return qualified(node.value) + '.' + node.attr
        return ''
    node_classes = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    ros_classes = set()
    for _ in range(len(node_classes) + 1):
        for name, node in node_classes.items():
            if any(qualified(base) == 'rclpy.node.Node' or qualified(base) in ros_classes for base in node.bases):
                ros_classes.add(name)
    is_node = bool(ros_classes) or any(isinstance(node, ast.Call) and qualified(node.func) == 'rclpy.create_node' for node in ast.walk(tree))
    if not is_node:
        raise ValueError('未检测到 rclpy Node 子类或 rclpy.create_node()，不能确认为 ROS 2 节点。')
    main = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'main'), None)
    if main is None:
        raise ValueError('节点缺少顶层 main() 函数。请提供 def main(args=None)，供 console_scripts 调用。')
    required = len(main.args.posonlyargs) + len(main.args.args) - len(main.args.defaults)
    if required or any(default is None for default in main.args.kw_defaults):
        raise ValueError('main() 有必填参数，ros2 run 无法直接调用；请为参数设置默认值。')
    known = set(known_packages)
    for module in imported:
        top = module.split('.')[0]
        if top == info['name'] or top in sys.stdlib_module_names:
            continue
        if (top == 'rclpy' or any(part in {'msg', 'srv', 'action'} for part in module.split('.')[1:])
                or top in known or any((Path('/opt/ros') / distro / 'share' / top / 'package.xml').is_file() for distro in ('jazzy', 'humble'))):
            dependencies.add(top)
        elif (module_root / (top + '.py')).is_file() or (module_root / top).is_dir():
            continue
        else:
            unresolved.add(top)
    dependencies.add('rclpy')
    return {'source': str(source), 'text': text, 'module': '.'.join(relative.parts),
            'dependencies': sorted(dependencies), 'unresolved': sorted(unresolved), 'package': info}


def python_candidates(package_path, known_packages=()):
    root = Path(package_path).resolve()
    info = package_info(root)
    if info['build_type'] != 'ament_python':
        raise ValueError('请选择 ament_python 软件包注册已有 Python 节点。')
    results = []
    for source in sorted((root / info['name']).rglob('*.py')):
        if source.name == '__init__.py' or '__pycache__' in source.parts:
            continue
        try:
            details = analyze_python(root, source, known_packages)
            results.append({'path': str(source), 'label': str(source.relative_to(root)), 'valid': True,
                            'dependencies': details['dependencies']})
        except (ValueError, OSError, SyntaxError) as error:
            results.append({'path': str(source), 'label': str(source.relative_to(root)), 'valid': False, 'reason': str(error)})
    return results


def _cpp_without_comments(text, strings=False):
    pattern = r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*.*?\*/'
    return re.sub(pattern, lambda match: ' ' if strings or match.group().startswith(('/', '/*')) else match.group(), text, flags=re.S)


def analyze_cpp(package_path, source_path, known_packages=()):
    root = Path(package_path).resolve()
    info = package_info(root)
    if info['build_type'] != 'ament_cmake':
        raise ValueError('注册已有 C++ 文件需要标准 ament_cmake 软件包。')
    cmake = (root / 'CMakeLists.txt').read_text(encoding='utf-8')
    if re.search(r'\b(?:rosidl_generate_interfaces|ament_python_install_package)\s*\(', cmake):
        raise ValueError('这是接口包或混合包，请选择普通 C++ 节点包。')
    source = Path(source_path).resolve()
    if source.suffix not in {'.cpp', '.cc', '.cxx'} or not source.is_relative_to(root):
        raise ValueError('请选择此 ROS 包内的 C++ 源文件。')
    texts = {}
    headers = set()
    pending = [source]
    while pending:
        current = pending.pop()
        if str(current) in texts:
            continue
        if len(texts) >= 100:
            raise ValueError('本地头文件过多，无法完成静态检测，请缩小节点文件依赖。')
        text = current.read_text(encoding='utf-8')
        texts[str(current)] = text
        cleaned = _cpp_without_comments(text)
        for header in re.findall(r'^\s*#\s*include\s*[<"]([^>"\n]+)[>"]', cleaned, re.M):
            headers.add(header)
            for candidate in (current.parent / header, root / 'include' / header):
                resolved = candidate.resolve()
                if resolved.is_relative_to(root) and resolved.is_file() and resolved.suffix in {'.h', '.hpp', '.hxx'}:
                    pending.append(resolved)
                    break
    own_code = _cpp_without_comments(texts[str(source)], strings=True)
    if not re.search(r'\bint\s+main\s*\([^;{}]*\)\s*\{', own_code):
        raise ValueError('此 C++ 文件缺少 int main(...) 定义，不能直接注册为可执行节点。请选择含 main 的源文件。')
    code = '\n'.join(_cpp_without_comments(text, strings=True) for text in texts.values())
    is_node = bool(re.search(r'\b(?:rclcpp::Node|rclcpp_lifecycle::LifecycleNode)\b', code))
    if not is_node:
        raise ValueError('未检测到 rclcpp::Node 或 LifecycleNode。请检查节点定义及包含的本地头文件。')
    dependencies = {'rclcpp'}
    unresolved = set()
    for header in headers:
        if '/' not in header:
            continue
        top = header.split('/')[0]
        if top == info['name'] or any(str(file).endswith('/' + header) for file in texts):
            continue
        if (re.fullmatch(r'[a-z][a-z0-9_]*', top) and (top in known_packages
                or any(part in {'msg', 'srv', 'action'} for part in header.split('/')[1:])
                or any((Path('/opt/ros') / distro / 'share' / top / 'package.xml').is_file() for distro in ('jazzy', 'humble')))):
            dependencies.add(top)
        elif top not in {'rclcpp', 'sys', 'bits', 'linux', 'std', 'boost'}:
            unresolved.add(top)
    return {'source': str(source), 'package': info, 'dependencies': sorted(dependencies),
            'unresolved': sorted(unresolved), 'guards': [{'path': name, 'before': text} for name, text in texts.items()]}


def cpp_candidates(package_path, known_packages=()):
    root = Path(package_path).resolve()
    results = []
    for source in sorted((root / 'src').rglob('*')):
        if source.suffix not in {'.cpp', '.cc', '.cxx'} or not source.is_file():
            continue
        try:
            details = analyze_cpp(root, source, known_packages)
            results.append({'path': str(source), 'label': str(source.relative_to(root)), 'valid': True,
                            'dependencies': details['dependencies']})
        except (ValueError, OSError) as error:
            results.append({'path': str(source), 'label': str(source.relative_to(root)), 'valid': False, 'reason': str(error)})
    return results


def register_cmake(text, name, source, dependencies):
    # Only add fixed, literal CMake statements; never evaluate user CMake during preview.
    cleaned = re.sub(r'#[^\n]*', '', text)
    calls = re.findall(r'\badd_executable\s*\(([^)]*)\)', cleaned, re.S)
    target = next((shlex.split(call) for call in calls if shlex.split(call) and shlex.split(call)[0] == name), None)
    if target and source not in [part.strip('"') for part in target[1:]]:
        raise ValueError(f'CMake 目标 {name} 已指向其他源码，请检查已有构建目标。')
    marker = re.search(r'^\s*if\s*\(BUILD_TESTING\)|^\s*ament_package\s*\(\)', text, re.M)
    if target:
        marker = re.search(r'^\s*ament_package\s*\(\)', text, re.M)
    if not marker:
        raise ValueError('未找到原生 ament_package()，无法安全插入构建配置。')
    block = ''
    for dependency in dependencies:
        if not re.search(r'\bfind_package\s*\(\s*' + re.escape(dependency) + r'(?=\s|\))', cleaned):
            block += f'find_package({dependency} REQUIRED)\n'
    if not target:
        block += f'add_executable({name} "{source}")\ntarget_compile_features({name} PUBLIC cxx_std_17)\n'
    installed = any(name in shlex.split(call)[1:] and re.search(r'DESTINATION\s+"?lib/\$\{PROJECT_NAME\}', call) for call in re.findall(r'\binstall\s*\((TARGETS\s+[^)]*)\)', cleaned, re.S))
    linked = set()
    for call in re.findall(r'\bament_target_dependencies\s*\(([^)]*)\)', cleaned, re.S):
        parts = call.split()
        if parts and parts[0] == name:
            linked.update(parts[1:])
    missing = [dependency for dependency in dependencies if dependency not in linked]
    if missing:
        block += f'ament_target_dependencies({name} {" ".join(missing)})\n'
    if not installed:
        block += f'install(TARGETS {name} DESTINATION lib/${{PROJECT_NAME}})\n'
    if not block:
        return text
    # Local headers discovered above need the standard include directory.
    if not target:
        block += f'target_include_directories({name} PRIVATE "${{CMAKE_CURRENT_SOURCE_DIR}}/include")\n'
    return text[:marker.start()] + '\n# RDP registration: ' + name + '\n' + block + '\n' + text[marker.start():]


def plan_cpp_registration(package_path, source_path, name=None, known_packages=()):
    analysis = analyze_cpp(package_path, source_path, known_packages)
    root = Path(analysis['package']['path'])
    name = name or Path(source_path).stem
    if not re.fullmatch(r'[a-z][a-z0-9_]*', name) or name in store.CPP_KEYWORDS:
        raise ValueError('运行入口名须以小写字母开头，只含小写字母、数字和下划线，不能使用关键字。')
    source = Path(analysis['source']).relative_to(root).as_posix()
    if any(char in source for char in (';', '$', '#', '"', '\\', '\n', '\r')):
        raise ValueError('源码路径含 CMake 特殊字符，请调整文件名。')
    changes = []
    for filename in ('CMakeLists.txt', 'package.xml'):
        target = root / filename
        if target.is_symlink() or not target.resolve().is_relative_to(root):
            raise ValueError(f'拒绝通过链接改写 {filename}。')
        before = target.read_text(encoding='utf-8')
        if filename == 'CMakeLists.txt':
            after = register_cmake(before, name, source, analysis['dependencies'])
        else:
            after = before
            for dependency in analysis['dependencies']:
                after = _dependency_edit(after, dependency)
        if before != after:
            changes.append({'path': str(target), 'before': before, 'after': after})
    notes = ['已静态检测到 ROS 2 C++ 节点与 main()；保留已有源码，登记 CMake 目标、安装规则和依赖。',
             '检测到的 ROS 依赖：' + '、'.join(analysis['dependencies']),
             '检测覆盖所选源码及可定位的本地头文件；额外实现文件和第三方链接配置请自行补充。']
    if analysis['unresolved']:
        notes.append('未自动映射的第三方头文件目录：' + '、'.join(analysis['unresolved']) + '，请核对相应依赖与链接配置。')
    return {'package': analysis['package'], 'name': name, 'operation': 'register', 'notes': notes,
            'changes': changes, 'guards': analysis['guards']}


def plan_registration(package_path, source_path, name=None, known_packages=()):
    if package_info(Path(package_path).resolve())['build_type'] == 'ament_cmake':
        return plan_cpp_registration(package_path, source_path, name, known_packages)
    analysis = analyze_python(package_path, source_path, known_packages)
    root = Path(analysis['package']['path'])
    name = name or Path(source_path).stem
    if not re.fullmatch(r'[a-z][a-z0-9_]*', name) or keyword.iskeyword(name):
        raise ValueError('运行入口名须以小写字母开头，只含小写字母、数字和下划线。')
    changes = []
    for filename in ('setup.py', 'package.xml'):
        target = root / filename
        if target.is_symlink() or not target.resolve().is_relative_to(root):
            raise ValueError(f'拒绝通过链接改写 {filename}。')
        before = target.read_text(encoding='utf-8')
        if filename == 'setup.py':
            after = register_python(before, analysis['package']['name'], name, analysis['module'])
        else:
            after = before
            for dependency in analysis['dependencies']:
                after = _dependency_edit(after, dependency)
        if after != before:
            changes.append({'path': str(target), 'before': before, 'after': after})
    notes = ['已静态检测到 ROS 2 节点及可调用 main()；只登记入口和依赖，不修改已有源码。',
             '检测到的 ROS 依赖：' + '、'.join(analysis['dependencies']),
             '依赖分析覆盖所选文件的直接导入；动态导入和辅助模块中的依赖请自行补充。']
    if analysis['unresolved']:
        notes.append('未自动写入的第三方或未识别导入：' + '、'.join(analysis['unresolved']) + '。Python 模块名不一定等于 ROS/rosdep 依赖名称，请核对后手动补充。')
    return {'package': analysis['package'], 'name': name, 'operation': 'register', 'notes': notes,
            'changes': changes, 'guards': [{'path': analysis['source'], 'before': analysis['text']}]}


def dispatch(action, payload):
    if action == 'inventory':
        return [item for item in store.inventory() if item['status'] == 'published' and item['enabled']]
    if action == 'workspace':
        root = workspace_root(payload['workspace'])
        return {'root': str(root), 'packages': packages(str(root)),
                'available_distros': [d for d in ('humble', 'jazzy') if (Path('/opt/ros') / d / 'setup.bash').is_file()]}
    if action == 'node_candidates':
        kind = package_info(Path(payload['package_path']).resolve())['build_type']
        discover = cpp_candidates if kind == 'ament_cmake' else python_candidates
        return discover(payload['package_path'], payload.get('known_packages', []))
    if action == 'python_candidates':
        return python_candidates(payload['package_path'], payload.get('known_packages', []))
    if action == 'plan_registration':
        return plan_registration(payload['package_path'], payload['source_path'], payload.get('name'), payload.get('known_packages', []))
    if action == 'plan_node':
        return plan_node(payload['package_path'], payload['name'])
    if action in {'create', 'ros_snapshot', 'ros_detail', 'executables'}:
        load_environment(payload['distro'], payload.get('workspace'), payload.get('domain'))
        if action == 'create':
            root = workspace_root(payload['workspace'])
            supplied_output = payload.get('output')
            if supplied_output is not None and (not isinstance(supplied_output, str) or not supplied_output.strip()):
                raise ValueError('请填写生成目录。')
            output = Path(supplied_output).expanduser() if supplied_output is not None else root / 'src'
            if not output.is_absolute():
                output = root / output
            output = output.resolve()
            plan = prepare_project(ProjectRequest(payload['template'], payload['name'], str(output),
                                   payload.get('parameters', {}), initialize_git=payload.get('git', False),
                                   ci=payload.get('ci', False)))
            path = create_project(plan)
            return {'path': str(path), 'workspace': str(plan.workspace), 'next_steps': plan.next_steps()}
        if action == 'executables':
            name = payload['name']
            if not re.fullmatch(r'[a-z][a-z0-9_]*', name):
                raise ValueError('软件包名称不合法。')
            result = subprocess.run(['ros2', 'pkg', 'executables', name], capture_output=True, text=True, timeout=20, check=True)
            return [line.split()[1] for line in result.stdout.splitlines() if len(line.split()) == 2]
        if action == 'ros_snapshot':
            return asdict(inspection.ros_snapshot())
        return inspection.ros_detail(payload['kind'], payload['name'])
    raise ValueError('不支持的 VS Code 操作。')


def main():
    response_fd = os.dup(sys.stdout.fileno())
    try:
        request = json.loads(sys.stdin.buffer.read(1024 * 1024))
        if not isinstance(request.get('payload', {}), dict):
            raise ValueError('payload 必须为对象。')
        # ros2 pkg create 及 Python 日志均进入 stderr，stdout 只发送一条 JSON 响应。
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        result = dispatch(request['action'], request.get('payload', {}))
        response = {'ok': True, 'result': result}
    except Exception as error:
        response = {'ok': False, 'error': str(error)}
    finally:
        sys.stdout.flush()
        os.dup2(response_fd, sys.stdout.fileno())
        os.close(response_fd)
    print(json.dumps(response, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
