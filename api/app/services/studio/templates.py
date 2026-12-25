"""How a project starts: stages by format, and the tasks that a format and a tool bring.

Everything here is a copy in the project afterwards, where the project manager can change it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Stage:
    title: str
    days: int
    gate: str = "none"
    rounds: int = 0
    tasks: tuple[str, ...] = ()
    #: Done once for the project, so only the first deliverable gets these tasks.
    once: bool = False


@dataclass(frozen=True)
class Format:
    kind: str
    stages: tuple[Stage, ...]
    #: The stage where the authoring tool is used. Its tasks are added there.
    make: str
    tools: tuple[str, ...]


_DISCOVERY = Stage(
    "Discovery",
    2,
    tasks=("Hold the kick-off call", "Collect source material and brand files"),
    once=True,
)
_QA = Stage("QA and accessibility audit", 3, "release", tasks=("Complete the release checklist",))
_GOLD = Stage("Gold", 1, tasks=("Prepare the hand-over files",))
_PUBLISHED = Stage("Published", 0)
_NEEDS = Stage(
    "Content strategy", 3,
    tasks=("Write measurable objectives", "List the gaps in the source material"),
    once=True,
)  # fmt: skip
_COURSE_TOOLS = ("storyline", "rise", "captivate", "ispring", "platform")

FORMATS: dict[str, Format] = {
    "course": Format(
        "course",
        (
            _DISCOVERY, _NEEDS,
            Stage("Storyboard", 5, "client", 2, ("Write the storyboard", "Write the quiz")),
            Stage("Prototype", 5, "client", 1, ("Build one module as a prototype",)),
            Stage("Alpha", 10, tasks=("Build all modules", "Review the build internally")),
            Stage("Beta", 5, "client", 2, ("Correct what the alpha review found",)),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Alpha", _COURSE_TOOLS,
    ),
    "microlearning": Format(
        "course",
        (
            _DISCOVERY,
            Stage("Storyboard", 2, "client", 1, ("Write one idea for each unit",)),
            Stage("Build", 3, tasks=("Build the units", "Check each unit takes under 7 minutes")),
            Stage("Beta", 2, "client", 1),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Build", _COURSE_TOOLS,
    ),
    "game": Format(
        "course",
        (
            _DISCOVERY, _NEEDS,
            Stage("Game design", 5, "client", 2, ("Describe rules, levels and scoring",
                                                  "Plan the way through without sound or speed")),
            Stage("Prototype", 5, "client", 2, ("Build one playable level",)),
            Stage("Alpha", 15, tasks=("Build all levels", "Test scoring and tracking")),
            Stage("Beta", 5, "client", 2),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Alpha", ("storyline", "captivate", "custom"),
    ),
    "video": Format(
        "video",
        (
            _DISCOVERY,
            Stage("Script", 3, "client", 2, ("Write the script", "List what is on screen")),
            Stage("Production", 7, tasks=("Record or draw the scenes", "Record the voice",
                                          "Record releases for voices and people")),
            Stage("First cut", 3, "client", 2, ("Edit the first cut",)),
            Stage("Captions", 2, tasks=("Write captions in each language",)),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Production", ("camera", "animation", "screen_recording"),
    ),
    "guide": Format(
        "guide",
        (
            _DISCOVERY,
            Stage("Draft", 3, tasks=("Draft from the approved source", "Check every citation")),
            Stage("Client review", 3, "client", 2),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Draft", ("platform",),
    ),
    "ilt_kit": Format(
        "document",
        (
            _DISCOVERY, _NEEDS,
            Stage("Outline", 3, "client", 1, ("Plan the session by the clock",)),
            Stage("Materials", 7, tasks=("Write the facilitator guide", "Write the workbook")),
            Stage("Client review", 5, "client", 2),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Materials", ("powerpoint",),
    ),
    "localisation": Format(
        "course",
        (
            _DISCOVERY,
            Stage("Text and glossary", 2, "client", 1, ("Extract the text",
                                                        "Agree the glossary")),
            Stage("Translation", 7, tasks=("Translate", "Review by a second person",
                                           "Complete the cultural checklist")),
            Stage("Voice and subtitles", 5, tasks=("Record the voice", "Do the listening check")),
            Stage("Build", 4, tasks=("Put the translation into the build",
                                     "Check layout and text direction")),
            Stage("Client review", 4, "client", 2),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Build", _COURSE_TOOLS,
    ),
    "application": Format(
        "application",
        (
            _DISCOVERY,
            Stage("Requirements", 3, "client", 1, ("Write down what it does and for whom",)),
            Stage("Screens", 5, "client", 2, ("Draw the screens",)),
            Stage("Development", 15, tasks=("Write the test cases", "Review the code")),
            Stage("Beta", 5, "client", 2),
            _QA, _GOLD, _PUBLISHED,
        ),
        "Development", ("web_app",),
    ),
}  # fmt: skip

TOOLS: dict[str, tuple[str, ...]] = {
    "storyline": (
        "Set up the Storyline file from the brand template",
        "Turn on the modern player and set the focus order of every slide",
        "Publish as SCORM 2004 and upload the package",
    ),
    "rise": (
        "Set up the Rise theme",
        "Write alternative text for every picture block",
        "Export as SCORM 2004 and upload the package",
    ),
    "captivate": (
        "Set up the Captivate project and its breakpoints",
        "Name every object for screen readers",
        "Publish as SCORM 2004 and upload the package",
    ),
    "ispring": (
        "Set up the PowerPoint template for iSpring",
        "Set slide titles and reading order",
        "Publish as SCORM 2004 and upload the package",
    ),
    "platform": ("Build the content on this platform",),
    "custom": ("Set up the code project", "Report progress through cmi5 or xAPI"),
    "web_app": ("Set up the code project and its test address",),
    "camera": ("Plan the shoot, the location and safety on site",),
    "animation": ("Draw the style frames",),
    "screen_recording": ("Prepare demo data without personal details",),
    "powerpoint": ("Set up the brand template and the slide titles",),
}


def stages(format_: str, tool: str) -> list[Stage]:
    chosen = FORMATS[format_]
    return [
        Stage(s.title, s.days, s.gate, s.rounds, (*TOOLS[tool], *s.tasks))
        if s.title == chosen.make
        else s
        for s in chosen.stages
    ]
