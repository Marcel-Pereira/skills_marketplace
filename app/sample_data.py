# Made-up data so the screens have something to show before the database exists.
# The routes now read everything (including chat messages) from the database. Only the
# PEOPLE list is still used, by the tests, as a set of example users to save in the database.
# Skill names here must match the fixed catalog in seed.py, because the pickers only offer
# catalog skills and anything else is dropped when the profile is saved.

# Stands in for whoever is signed in, until real accounts exist.
CURRENT_USER = {"name": "You", "teaches": ["Python", "Statistics"], "learns": ["Spanish", "Guitar", "Graphic Design"]}

# Everyone else. Each person lists what they can teach and what they want to learn.
PEOPLE = [
    {"name": "Linh", "teaches": ["Python", "Data Analysis"], "learns": ["Guitar", "Spanish"]},
    {"name": "Mateo", "teaches": ["Spanish", "Guitar"], "learns": ["Python"]},
    {"name": "Jiwoo", "teaches": ["Graphic Design", "Photography"], "learns": ["Public Speaking"]},
    {"name": "Anna", "teaches": ["Statistics", "Creative Writing"], "learns": ["Graphic Design", "Cooking"]},
    {"name": "Priya", "teaches": ["Public Speaking", "Marketing"], "learns": ["Video Editing"]},
    {"name": "Sam", "teaches": ["JavaScript", "Video Editing"], "learns": ["Mandarin Chinese", "Statistics"]},
    {"name": "Wei", "teaches": ["Mandarin Chinese", "Cooking"], "learns": ["JavaScript", "Creative Writing"]},
]
