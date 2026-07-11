"""Search for a UI component in HarmonyOS simulator by text and return its center coordinates.

Usage:
    python search_component.py <text>

This script:
1. Dumps the UI layout from the simulator via hdc
2. Receives the tree.json to the current working directory
3. Searches for nodes whose text matches the given text
4. Prints the center coordinates of matching components
"""

import json
import os
import re
import subprocess
import sys
import time


def run_cmd(cmd: str, cwd: str = ".") -> tuple[int, str, str]:
    """Run a shell command and return (returncode, stdout, stderr)."""
    if sys.platform == "win32":
        result = subprocess.run(
            ["powershell", "-Command", cmd],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    else:
        result = subprocess.run(
            cmd,
            shell=True,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    return result.returncode, result.stdout, result.stderr


def parse_bounds(bounds_str: str) -> tuple[int, int, int, int]:
    """Parse bounds string like '[0,0][1320,2856]' into (x1, y1, x2, y2)."""
    coords = re.findall(r"\d+", bounds_str)
    if len(coords) >= 4:
        return int(coords[0]), int(coords[1]), int(coords[2]), int(coords[3])
    raise ValueError(f"Invalid bounds format: {bounds_str}")


def search_in_tree(node, target_text: str, results: list[dict], path: str = "root"):
    """Recursively search the UI tree for nodes matching the target text."""
    if isinstance(node, dict):
        attrs = node.get("attributes", {})
        node_text = attrs.get("text", "")
        node_id = attrs.get("id", "")
        node_type = attrs.get("type", "")
        node_bounds = attrs.get("bounds", "")

        # Match on text
        if target_text and node_text and target_text in node_text:
            if node_bounds:
                try:
                    x1, y1, x2, y2 = parse_bounds(node_bounds)
                    cx = (x1 + x2) // 2
                    cy = (y1 + y2) // 2
                    results.append({
                        "text": node_text,
                        "id": node_id,
                        "type": node_type,
                        "bounds": node_bounds,
                        "center_x": cx,
                        "center_y": cy,
                        "path": path,
                    })
                except ValueError:
                    pass

        # Recurse into children
        children = node.get("children", [])
        if isinstance(children, list):
            for i, child in enumerate(children):
                child_path = f"{path}/child[{i}]"
                search_in_tree(child, target_text, results, child_path)
        elif isinstance(children, dict):
            search_in_tree(children, target_text, results, f"{path}/child")

    elif isinstance(node, list):
        for i, item in enumerate(node):
            search_in_tree(item, target_text, results, f"{path}/item[{i}]")


def main():
    if len(sys.argv) < 2:
        print("Error: No search text provided. Usage: python search_component.py <text>")
        sys.exit(1)

    target_text = sys.argv[1]
    cwd = os.path.dirname(os.path.abspath(__file__))
    remote_path = "/data/local/tmp/tree.json"
    local_path = os.path.join(cwd, "tree.json")

    # Step 1: Dump UI layout from simulator
    print(f"Dumping UI layout from simulator...")
    ret, out, err = run_cmd(f'hdc shell uitest dumpLayout -p {remote_path}')
    if ret != 0:
        print(f"Error: dumpLayout failed (ret={ret}): {err}")
        sys.exit(1)
    time.sleep(1)

    # Step 2: Receive tree.json to local
    print(f"Receiving {remote_path} to local...")
    ret, out, err = run_cmd(f'hdc file recv {remote_path} "{local_path}"')
    if ret != 0 or not os.path.exists(local_path):
        print(f"Error: file recv failed (ret={ret}): {err}")
        sys.exit(1)

    # Clean up remote file
    run_cmd(f"hdc shell rm {remote_path}")

    # Step 3: Parse and search
    try:
        with open(local_path, "r", encoding="utf-8") as f:
            ui_tree = json.load(f)
    except Exception as e:
        print(f"Error: Failed to parse tree.json: {e}")
        sys.exit(1)

    results: list[dict] = []
    search_in_tree(ui_tree, target_text, results)

    if not results:
        print(f"Not found: No component with text containing '{target_text}'")
        # Also clean up local file
        # if os.path.exists(local_path):
            # os.remove(local_path)
        sys.exit(0)

    print(f"Found {len(results)} component(s) matching text '{target_text}':\n")
    for i, r in enumerate(results):
        print(f"  [{i}] text=\"{r['text']}\" | id=\"{r['id']}\" | type=\"{r['type']}\"")
        print(f"      bounds={r['bounds']} | center=({r['center_x']}, {r['center_y']})")
        print(f"      path={r['path']}")
        print()

    # Clean up local file
    # if os.path.exists(local_path):
        # os.remove(local_path)


if __name__ == "__main__":
    main()
