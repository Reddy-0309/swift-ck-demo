"""What each figure means. The screen and the PDF both show these words next to the figure."""

from __future__ import annotations

TEXTS: dict[str, str] = {
    "period": "One calendar quarter in the organisation's time zone, until the end of yesterday "
    "if the quarter is still running. People under 18 are never counted.",
    "hidden": "Hidden means that fewer than {minimum} people are in the group, or that another "
    "hidden group could be worked out from this one.",
    "started": "Course rounds that people started in the quarter.",
    "completed": "Course rounds finished in the quarter: every required step done. The same people "
    "are not always in Started and Completed.",
    "departments": "Completed rounds by the department that people belong to today.",
    "survey": "Answers to the course survey. They carry no name. They are added {minimum} at a "
    "time, so the newest answers may still be waiting. Nobody has to answer, so this shows what "
    "people who answered think.",
    "gain": "People who took both the quiz before and the quiz after, and finished the second one "
    "in the quarter. Each score is the average of first attempts, in percent. There is no "
    "comparison group.",
    "items": "First attempts finished in the quarter. Right is the share of correct answers. "
    "Separates compares each answer with the rest of the same person's quiz: below 0.1 the "
    "question may mislead. It needs 20 answers.",
    "observed": "What managers saw people do in the quarter, using a checklist. Each person counts "
    "once on each side: with the last observation before finishing the course, and the last one "
    "after. Managers choose whom and when they observe.",
    "transfer": "People who finished in the quarter at least 30 days ago, and how many of them "
    "opened a guide linked to the course in the 30 days before and the 30 days after. Use through "
    "another company system is not included, because it carries no name.",
    "kpis": "Business figures that the client measured and imported, for the 12 months until the "
    "end of the quarter. They are shown next to the training. They do not prove that the training "
    "caused a change.",
    "answers": "Requests for guidance in the quarter, in every channel. Answered means that an "
    "approved guide was shown. These count requests, not people.",
    "needs": "Requests without an answer, grouped by what they were about. These count requests, "
    "not people. Typed questions are not shown here.",
}


def texts(minimum: int, *names: str) -> dict[str, str]:
    return {n: TEXTS[n].format(minimum=minimum) for n in names}
