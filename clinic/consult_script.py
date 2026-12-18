"""The consult guide: five timed phases that teach the doctor how to open and close a visit
on time, without rushing the patient. Each phase gets a share of the appointment length."""

PHASES = [
    {
        "key": "open",
        "name": "Open the visit",
        "share": 0.10,
        "prompts": [
            "Greet the patient by name and introduce yourself.",
            "Ask: “What brings you in today?” and let them finish without interrupting.",
            "Set the agenda: “We have {minutes} minutes. What matters most to cover today?”",
        ],
    },
    {
        "key": "listen",
        "name": "Listen and take the history",
        "share": 0.30,
        "prompts": [
            "Symptoms: when they started, how they changed, what makes them better or worse.",
            "Current medicines, allergies, relevant past conditions.",
            "Summarise back: “So what I'm hearing is…” and check you understood.",
        ],
    },
    {
        "key": "examine",
        "name": "Examine and review studies",
        "share": 0.25,
        "prompts": [
            "Examine, explaining what you are doing as you go.",
            "Review any results or studies the patient brought.",
        ],
    },
    {
        "key": "plan",
        "name": "Explain and agree on a plan",
        "share": 0.20,
        "prompts": [
            "Explain what you found in plain language.",
            "Agree on the treatment together; check it fits the patient's life.",
            "Teach-back: ask the patient to tell you the plan in their own words.",
        ],
    },
    {
        "key": "close",
        "name": "Close the visit",
        "share": 0.15,
        "prompts": [
            "Ask: “What questions do you have?” — make sure every doubt is answered.",
            "Write the prescription, studies and follow-up in the form below.",
            "Confirm next steps, thank the patient by name, and press Finish.",
        ],
    },
]


def plan_for(minutes):
    """Phases with start/end offsets in seconds for an appointment of `minutes` length."""
    total = minutes * 60
    cursor = 0
    plan = []
    for index, phase in enumerate(PHASES):
        end = total if index == len(PHASES) - 1 else cursor + round(phase["share"] * total)
        plan.append({
            **phase,
            "prompts": [p.format(minutes=minutes) for p in phase["prompts"]],
            "start": cursor,
            "end": end,
            "minutes": round((end - cursor) / 60, 1),
        })
        cursor = end
    return plan
