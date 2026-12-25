import logging
logger = logging.getLogger(__name__)
import os
import json
import sys
import re
import ast

def parse_python_file(content, rel_path, file_node_id):
    nodes = []
    links = []
    try:
        tree = ast.parse(content)
        # Scan for classes and their methods
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                class_id = f"{file_node_id}_class_{node.name.lower()}"
                nodes.append({
                    'label': f"Class: {node.name}",
                    'file_type': 'code',
                    'node_type': 'class',
                    'source_file': rel_path,
                    'source_location': f"L{node.lineno}",
                    'id': class_id
                })
                links.append({
                    'source': file_node_id,
                    'target': class_id,
                    'type': 'defines'
                })
                
                # Scan methods in class
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        method_id = f"{class_id}_method_{item.name.lower()}"
                        nodes.append({
                            'label': f"Method: {node.name}::{item.name}",
                            'file_type': 'code',
                            'node_type': 'method',
                            'source_file': rel_path,
                            'source_location': f"L{item.lineno}",
                            'id': method_id
                        })
                        links.append({
                            'source': class_id,
                            'target': method_id,
                            'type': 'defines'
                        })
        
        # Scan for top-level functions (not inside classes)
        for item in tree.body:
            if isinstance(item, ast.FunctionDef):
                func_id = f"{file_node_id}_func_{item.name.lower()}"
                nodes.append({
                    'label': f"Function: {item.name}",
                    'file_type': 'code',
                    'node_type': 'function',
                    'source_file': rel_path,
                    'source_location': f"L{item.lineno}",
                    'id': func_id
                })
                links.append({
                    'source': file_node_id,
                    'target': func_id,
                    'type': 'defines'
                })
    except Exception as _exc:
        logger.debug("ignored %s", _exc)
    return nodes, links

def parse_php_file(content, rel_path, file_node_id):
    nodes = []
    links = []
    class_pattern = re.compile(r'(?:class|interface|trait)\s+(\w+)', re.IGNORECASE)
    method_pattern = re.compile(r'(?:public|protected|private)?\s+function\s+(\w+)\s*\(', re.IGNORECASE)
    
    lines = content.splitlines()
    current_class_id = None
    
    for i, line in enumerate(lines, 1):
        class_match = class_pattern.search(line)
        if class_match:
            class_name = class_match.group(1)
            current_class_id = f"{file_node_id}_class_{class_name.lower()}"
            nodes.append({
                'label': f"Class: {class_name}",
                'file_type': 'code',
                'node_type': 'class',
                'source_file': rel_path,
                'source_location': f"L{i}",
                'id': current_class_id
            })
            links.append({
                'source': file_node_id,
                'target': current_class_id,
                'type': 'defines'
            })
            continue
            
        method_match = method_pattern.search(line)
        if method_match:
            method_name = method_match.group(1)
            if current_class_id:
                method_id = f"{current_class_id}_method_{method_name.lower()}"
                label = f"Method: {method_name}"
                parent = current_class_id
                node_type = 'method'
            else:
                method_id = f"{file_node_id}_func_{method_name.lower()}"
                label = f"Function: {method_name}"
                parent = file_node_id
                node_type = 'function'
                
            nodes.append({
                'label': label,
                'file_type': 'code',
                'node_type': node_type,
                'source_file': rel_path,
                'source_location': f"L{i}",
                'id': method_id
            })
            links.append({
                'source': parent,
                'target': method_id,
                'type': 'defines'
            })
    return nodes, links

def parse_js_file(content, rel_path, file_node_id):
    nodes = []
    links = []
    class_pattern = re.compile(r'class\s+(\w+)', re.IGNORECASE)
    func_pattern = re.compile(r'(?:function\s+(\w+)|(\w+)\s*=\s*(?:\([^)]*\)|[^=)]+)\s*=>|(\w+)\s*\([^)]*\)\s*\{)', re.IGNORECASE)
    
    lines = content.splitlines()
    current_class_id = None
    
    for i, line in enumerate(lines, 1):
        class_match = class_pattern.search(line)
        if class_match:
            class_name = class_match.group(1)
            current_class_id = f"{file_node_id}_class_{class_name.lower()}"
            nodes.append({
                'label': f"Class: {class_name}",
                'file_type': 'code',
                'node_type': 'class',
                'source_file': rel_path,
                'source_location': f"L{i}",
                'id': current_class_id
            })
            links.append({
                'source': file_node_id,
                'target': current_class_id,
                'type': 'defines'
            })
            continue
            
        func_match = func_pattern.search(line)
        if func_match:
            func_name = next((g for g in func_match.groups() if g), None)
            if func_name and func_name not in ('if', 'for', 'while', 'switch', 'catch', 'function'):
                if current_class_id:
                    func_id = f"{current_class_id}_method_{func_name.lower()}"
                    label = f"Method: {func_name}"
                    parent = current_class_id
                    node_type = 'method'
                else:
                    func_id = f"{file_node_id}_func_{func_name.lower()}"
                    label = f"Function: {func_name}"
                    parent = file_node_id
                    node_type = 'function'
                    
                nodes.append({
                    'label': label,
                    'file_type': 'code',
                    'node_type': node_type,
                    'source_file': rel_path,
                    'source_location': f"L{i}",
                    'id': func_id
                })
                links.append({
                    'source': parent,
                    'target': func_id,
                    'type': 'defines'
                })
    return nodes, links

CODE_EXTS = {'.php', '.js', '.jsx', '.py', '.ts', '.tsx', '.mts', '.cts', '.vue'}

def parse_ts_file(content, rel_path, file_node_id, line_offset=0):
    nodes = []
    links = []
    class_pattern = re.compile(r'^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)')
    iface_pattern = re.compile(r'^\s*(?:export\s+)?(?:default\s+)?interface\s+(\w+)')
    enum_pattern = re.compile(r'^\s*(?:export\s+)?(?:declare\s+)?(?:const\s+)?enum\s+(\w+)')
    type_pattern = re.compile(r'^\s*(?:export\s+)?type\s+(\w+)\s*=')
    func_pattern = re.compile(r'^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+(\w+)|^\s*(?:export\s+)?const\s+(\w+)\s*[:=][^=]*=>')
    method_pattern = re.compile(r'^\s*(?:public|private|protected|static|async|readonly|override|abstract|\*)\s+[\w\s\*]*?(\w+)\s*\(')

    lines = content.splitlines()
    current_class_id = None
    depth = 0
    class_depth = 0

    def emit_type(name, kind, lineno):
        type_id = f"{file_node_id}_{kind}_{name.lower()}"
        nodes.append({
            'label': f"{kind.capitalize()}: {name}",
            'file_type': 'code',
            'node_type': 'class',
            'source_file': rel_path,
            'source_location': f"L{lineno}",
            'id': type_id
        })
        links.append({'source': file_node_id, 'target': type_id, 'type': 'defines'})
        return type_id

    for i, line in enumerate(lines, 1):
        lineno = i + line_offset
        if current_class_id and depth <= class_depth:
            current_class_id = None
        full_line = line
        m = class_pattern.match(line)
        if m:
            class_depth = depth
            current_class_id = emit_type(m.group(1), 'class', lineno)
            line = line[m.end():]
            if '{' in line:
                line = line.split('{', 1)[1]
            m = None
        m = iface_pattern.match(line) or enum_pattern.match(line)
        if m:
            emit_type(m.group(1), 'interface' if 'interface' in line else 'enum', lineno)
            continue
        m = type_pattern.match(line)
        if m:
            emit_type(m.group(1), 'type', lineno)
            continue
        m = func_pattern.match(line)
        if not m and current_class_id:
            mm = method_pattern.match(line)
            if mm and mm.group(1) not in ('if', 'for', 'while', 'switch', 'catch', 'return'):
                m = mm
        if m:
            try:
                func_name = m.group(1) or m.group(2)
            except IndexError:
                func_name = m.group(1)
            if func_name and func_name not in ('if', 'for', 'while', 'switch', 'catch'):
                if current_class_id:
                    func_id = f"{current_class_id}_method_{func_name.lower()}"
                    label, parent, ntype = f"Method: {func_name}", current_class_id, 'method'
                else:
                    func_id = f"{file_node_id}_func_{func_name.lower()}"
                    label, parent, ntype = f"Function: {func_name}", file_node_id, 'function'
                nodes.append({
                    'label': label, 'file_type': 'code', 'node_type': ntype,
                    'source_file': rel_path, 'source_location': f"L{lineno}", 'id': func_id
                })
                links.append({'source': parent, 'target': func_id, 'type': 'defines'})
        depth += full_line.count('{') - full_line.count('}')
        if current_class_id and depth <= class_depth:
            current_class_id = None
    return nodes, links

def parse_vue_file(content, rel_path, file_node_id):
    nodes = []
    links = []
    script_re = re.compile(r'<script[^>]*>(.*?)</script>', re.IGNORECASE | re.DOTALL)
    blocks = list(script_re.finditer(content))
    comp_name = os.path.splitext(os.path.basename(rel_path))[0]
    name_match = re.search(r"name\s*:\s*['\"]([\w-]+)['\"]", content)
    if name_match:
        comp_name = name_match.group(1)
    comp_id = f"{file_node_id}_component_{comp_name.lower().replace('-', '_')}"
    script_start = content[:blocks[0].start()].count('\n') + 1 if blocks else 1
    nodes.append({
        'label': f"Component: {comp_name}",
        'file_type': 'code',
        'node_type': 'class',
        'source_file': rel_path,
        'source_location': f"L{script_start}",
        'id': comp_id
    })
    links.append({'source': file_node_id, 'target': comp_id, 'type': 'defines'})
    for b in blocks:
        body_start = content[:b.start(1)].count('\n')
        s_nodes, s_links = parse_ts_file(b.group(1), rel_path, comp_id, line_offset=body_start)
        nodes.extend(s_nodes)
        links.extend(s_links)
    return nodes, links

try:
    from utils.ignore_rules import is_ignored_dir, is_ignored_file, is_source_code_file
except ImportError:
    from .ignore_rules import is_ignored_dir, is_ignored_file, is_source_code_file

def generate_graph(project_dir, output_path):
    print(f"Scanning directory: {project_dir}")
    nodes = []
    links = []

    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if not is_ignored_dir(d)]
        
        for file in files:
            if is_ignored_file(file):
                continue
                
            full_path = os.path.join(root, file)
            rel_path = os.path.relpath(full_path, project_dir).replace('\\', '/')
            
            file_node_id = rel_path.replace('/', '_').replace('.', '_').lower()
            file_ext = os.path.splitext(file)[1].lower()
            
            # File Type Classification
            if file_ext in CODE_EXTS:
                file_type = 'code'
            elif file_ext in ['.json', '.yml', '.yaml', '.xml', '.env']:
                file_type = 'config'
            else:
                file_type = 'doc'
                
            # Create primary File Node
            file_node = {
                'label': file,
                'file_type': file_type,
                'node_type': 'file',
                'source_file': rel_path,
                'source_location': 'L1',
                'id': file_node_id
            }
            nodes.append(file_node)
            
            # Parse Semantic Code Nodes
            if file_type == 'code':
                try:
                    with open(full_path, 'r', encoding='utf-8', errors='ignore') as f:
                        content = f.read()
                    
                    if file_ext == '.py':
                        f_nodes, f_links = parse_python_file(content, rel_path, file_node_id)
                    elif file_ext == '.php':
                        f_nodes, f_links = parse_php_file(content, rel_path, file_node_id)
                    elif file_ext in ('.js', '.jsx'):
                        f_nodes, f_links = parse_js_file(content, rel_path, file_node_id)
                    elif file_ext in ('.ts', '.tsx', '.mts', '.cts'):
                        f_nodes, f_links = parse_ts_file(content, rel_path, file_node_id)
                    elif file_ext == '.vue':
                        f_nodes, f_links = parse_vue_file(content, rel_path, file_node_id)
                    else:
                        f_nodes, f_links = [], []
                        
                    nodes.extend(f_nodes)
                    links.extend(f_links)
                except Exception as e:
                    print(f"Warning: Failed to parse AST for '{rel_path}': {e}")
            
    graph_data = {
        "directed": True,
        "multigraph": False,
        "graph": {},
        "nodes": nodes,
        "links": links,
        "hyperedges": []
    }
    
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, 'w') as f:
        json.dump(graph_data, f, indent=2)
        
    print(f"Graph generated with {len(nodes)} nodes and {len(links)} semantic links at: {output_path}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python generate_project_graph.py <project_dir> <output_path>")
        sys.exit(1)
    generate_graph(sys.argv[1], sys.argv[2])
