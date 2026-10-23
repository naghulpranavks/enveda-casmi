import json
import ast

def validate_notebook(path):
    print(f'Validating AST for: {path}')
    with open(path, 'r', encoding='utf-8') as f:
        nb = json.load(f)

    errors = 0
    for i, cell in enumerate(nb['cells']):
        if cell['cell_type'] == 'code':
            src = ''.join(cell.get('source', []))
            # Remove jupyter magic commands like !pip, %matplotlib
            clean_lines = []
            for line in src.split('\n'):
                if line.strip().startswith('!') or line.strip().startswith('%'):
                    clean_lines.append(f'# {line}')
                else:
                    clean_lines.append(line)
            clean_src = '\n'.join(clean_lines)
            try:
                ast.parse(clean_src)
            except SyntaxError as e:
                print(f'SyntaxError in Cell {i}: {e}')
                errors += 1
            except Exception as e:
                print(f'Error in Cell {i}: {e}')
                errors += 1

    if errors == 0:
        print('All code cells passed AST validation with 0 syntax errors!')
    else:
        print(f'Found {errors} syntax errors!')

if __name__ == '__main__':
    validate_notebook('dist/alphams_apex/casmi26-alphams-apex.ipynb')
