#!/usr/bin/env python3
"""
render_worker.py — subprocess worker for matplotlib diagram rendering.
Called by server.py via subprocess.run().
Reads DiagramSpec JSON from stdin, writes base64-encoded PNG to stdout.
"""
import sys, os, json, base64

def main():
    try:
        spec_json = sys.stdin.read()
        spec_dict = json.loads(spec_json)
    except Exception as e:
        sys.stderr.write(f"[render_worker] JSON parse error: {e}\n")
        sys.exit(1)

    # Add project root to path
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)

    try:
        import matplotlib
        matplotlib.use("Agg")
        from tools.flowchart_tool import render_spec_to_bytes
        png = render_spec_to_bytes(spec_dict)
        if png:
            sys.stdout.buffer.write(base64.b64encode(png))
            sys.exit(0)
        else:
            sys.stderr.write("[render_worker] render_spec_to_bytes returned empty\n")
            sys.exit(2)
    except Exception as e:
        import traceback
        sys.stderr.write(f"[render_worker] Render error: {e}\n{traceback.format_exc()}\n")
        sys.exit(3)


if __name__ == "__main__":
    main()
