# Capstone

The final deliverables for the AI Architecture Design course.

| Deliverable | Status | Link |
| --- | --- | --- |
| Architecture document (PDF, 8 pages, sections A to E) | Done | [architecture-document.pdf](architecture-document.pdf) |
| Architecture document source | Done | [architecture-document.md](architecture-document.md), built by [`tools/build_capstone_pdf.py`](../tools/build_capstone_pdf.py) |
| Slides | Coming | |
| Diagrams C1, C2, C3 | Done | [C1](../diagrams/src/capstone-c1-context.drawio), [C2](../diagrams/src/capstone-c2-deployment.drawio), [C3](../diagrams/src/capstone-c3-dual-path.drawio), explained in [06-architecture-views.md](../docs/06-architecture-views.md) |
| Runnable PoC with 9 eval cases | Done | [poc/README.md](../poc/README.md) |
| Demo video | Coming | |

To rebuild the PDF (needs Google Chrome or Chromium):

```bash
python -m venv tools/.venv && tools/.venv/bin/pip install -r tools/requirements-docs.txt
tools/.venv/bin/python tools/build_capstone_pdf.py
```
