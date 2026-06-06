"""
Test integration of diagram_tool.py with the procedure generation workflow.
This test verifies that the PIL-based BPMN renderer correctly processes
diagram_spec format from the LLM.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

def test_diagram_spec_conversion():
    """Test conversion from LLM diagram_spec format to BPMN PIL format"""
    from tools.diagram_tool import convert_diagram_spec_to_bpmn
    
    # Sample diagram_spec from LLM (similar to what graph.py generates)
    diagram_spec = {
        "swimlanes": [
            {"name": "Customer", "fill": "#C0415A", "text_color": "#FFFFFF"},
            {"name": "Sales", "fill": "#C0415A", "text_color": "#FFFFFF"}
        ],
        "nodes": [
            {"id": "start", "label": "Start", "shape": "oval", "swimlane": "Customer", "col": 0, "row": 0},
            {"id": "order", "label": "Place Order", "shape": "rect", "swimlane": "Customer", "col": 0, "row": 1},
            {"id": "receive", "label": "Receive Order", "shape": "rect", "swimlane": "Sales", "col": 1, "row": 1},
            {"id": "end", "label": "Complete", "shape": "oval", "swimlane": "Sales", "col": 1, "row": 2}
        ],
        "edges": [
            {"src": "start", "dst": "order", "label": ""},
            {"src": "order", "dst": "receive", "label": "Submit"},
            {"src": "receive", "dst": "end", "label": "Process"}
        ]
    }
    
    lanes, nodes, flows = convert_diagram_spec_to_bpmn(diagram_spec)
    
    print("✅ Conversion successful!")
    print(f"   Lanes: {lanes}")
    print(f"   Nodes: {len(nodes)} nodes")
    print(f"   Flows: {len(flows)} flows")
    
    assert len(lanes) == 2, "Should have 2 swimlanes"
    assert len(nodes) == 4, "Should have 4 nodes"
    assert len(flows) == 3, "Should have 3 flows"
    assert "start" in nodes, "Should have start node"
    assert nodes["start"]["type"] == "startEvent", "Start should be startEvent type"
    
    return True


def test_render_to_bytes():
    """Test rendering diagram_spec to PNG bytes"""
    from tools.diagram_tool import render_spec_to_bytes
    
    diagram_spec = {
        "swimlanes": [
            {"name": "Actor1", "fill": "#C0415A", "text_color": "#FFFFFF"},
            {"name": "Actor2", "fill": "#C0415A", "text_color": "#FFFFFF"}
        ],
        "nodes": [
            {"id": "n1", "label": "Start", "shape": "oval", "swimlane": "Actor1", "col": 0, "row": 0},
            {"id": "n2", "label": "Task", "shape": "rect", "swimlane": "Actor2", "col": 1, "row": 1},
            {"id": "n3", "label": "End", "shape": "oval", "swimlane": "Actor2", "col": 1, "row": 2}
        ],
        "edges": [
            {"src": "n1", "dst": "n2", "label": "Flow"},
            {"src": "n2", "dst": "n3", "label": "Complete"}
        ]
    }
    
    png_bytes = render_spec_to_bytes(diagram_spec)
    
    assert png_bytes, "Should return non-empty bytes"
    assert len(png_bytes) > 1000, "PNG should be substantial size"
    assert png_bytes[:8] == b'\x89PNG\r\n\x1a\n', "Should be valid PNG header"
    
    print("✅ Rendering to bytes successful!")
    print(f"   Generated {len(png_bytes)} bytes")
    
    # Save test output
    output_path = "test/test_integration_output.png"
    with open(output_path, "wb") as f:
        f.write(png_bytes)
    print(f"   Saved to {output_path}")
    
    return True


def test_example_generation():
    """Test generating the example diagram"""
    from tools.diagram_tool import generate
    
    output_path = "test/test_example_output.png"
    img = generate(output_path)
    
    assert img is not None, "Should return image object"
    assert os.path.exists(output_path), "Should create output file"
    
    print("✅ Example generation successful!")
    print(f"   Image size: {img.width}x{img.height}px")
    print(f"   Saved to {output_path}")
    
    return True


if __name__ == "__main__":
    print("=" * 60)
    print("Testing diagram_tool.py integration")
    print("=" * 60)
    
    tests = [
        ("Diagram spec conversion", test_diagram_spec_conversion),
        ("Render to bytes", test_render_to_bytes),
        ("Example generation", test_example_generation)
    ]
    
    passed = 0
    failed = 0
    
    for name, test_func in tests:
        print(f"\n[TEST] {name}")
        try:
            if test_func():
                passed += 1
                print(f"✅ PASSED: {name}")
        except Exception as e:
            failed += 1
            print(f"❌ FAILED: {name}")
            print(f"   Error: {e}")
            import traceback
            traceback.print_exc()
    
    print("\n" + "=" * 60)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 60)
    
    sys.exit(0 if failed == 0 else 1)
