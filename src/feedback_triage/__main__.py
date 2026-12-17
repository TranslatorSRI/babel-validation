"""``python -m feedback_triage``: see the package's docstring and docs/feedback-triage.md."""

import sys

from feedback_triage import main

try:
    sys.exit(main())
except (RuntimeError, ValueError) as e:
    # A failed command or an entry that cannot be vouched for: the message is the whole story.
    sys.exit(f"feedback_triage: {e}")
