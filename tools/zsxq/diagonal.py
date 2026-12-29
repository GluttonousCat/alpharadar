"""Keep the template of the print the channel sets faintly across the middle of its pages,
from a file that has it on most of them, see ``overlays.diagonal_template_from``. The
template shows the channel's name: it is kept under output/, and is not committed.

    python -m tools.zsxq.diagonal <a file that has the print on most of its pages> <where to keep the template>
"""
import sys

from tools.zsxq.overlays import diagonal_template_from

if __name__ == "__main__":
    print("kept" if diagonal_template_from(sys.argv[1], sys.argv[2]) else "nothing kept")
