"""Demo data: 17 people with profiles, skills, chats and lessons in every state.

Load it with `flask --app app seed-demo` (or `make seed-demo`); the command loads the skill
catalog first. Every demo account's password is demo1234 and its security answer is "demo".
Safe to run again: it never changes an existing account. A demo person whose username
or email is already taken (by a real user or an earlier run) is skipped, along with their
lessons and messages. The README lists
the accounts and what each one shows.

Lesson times are set relative to when the command runs. To get fresh times, delete the
database (instance/skills.db) and run the command again.

Points are not typed in by hand. Each person starts with 3, and the lessons below
decide the rest (completed lessons move a point from learner to teacher; accepted lessons,
and requests the learner sent, reserve one of the learner's points), so balance, reserved
and available always add up.
"""
import datetime as dt
import uuid

from sqlalchemy import or_

from app import db
from app.models import Lesson, Listing, Message, SecurityQuestion, Skill, User

PASSWORD = "demo1234"
SECURITY_ANSWER = "demo"

# username: (country, timezone, date of birth, bio, teaches, learns)
# Popular skills (Python, Spanish, English, Guitar, Excel, Cooking, Photography, Yoga,
# Public Speaking, Statistics...) have several teachers and learners, so a new account
# that picks common skills sees matches right away.
PEOPLE = {
    # Main demo login: has every kind of lesson and chat (see LESSONS and MESSAGES).
    "demo": ("US", "America/New_York", "1998-04-12",
             "Demo account. Data analyst who wants to pick up a language and an instrument.",
             ["Python", "Statistics", "Excel"], ["Spanish", "Guitar", "Graphic Design"]),
    # All 3 of broke's points are reserved by accepted lessons, so 0 are available.
    "broke": ("GB", "Europe/London", "2003-09-30",
              "Demo account with no points left to spend. Shows what happens at 0 available.",
              ["Chess", "Trivia", "Board Games"], ["Python", "Piano", "Cooking"]),
    "mateo": ("AR", "America/Argentina/Buenos_Aires", "1995-02-08",
              "Musician from Buenos Aires. I play guitar in a tango band and I'm learning to code.",
              ["Spanish", "Guitar", "Tango", "Argentinian Cuisine"], ["Python", "Excel", "English"]),
    "carmen": ("ES", "Europe/Madrid", "1990-11-21",
               "Graphic designer from Madrid. I teach Spanish to beginners and want to get better at Python for data work.",
               ["Spanish", "Graphic Design", "Figma"], ["Python", "Statistics", "Data Analysis"]),
    "linh": ("VN", "Asia/Ho_Chi_Minh", "2001-06-03",
             "Economics student in Saigon. Happy to help with data, looking for music and language practice.",
             ["Data Analysis", "Vietnamese", "Excel"], ["Statistics", "Guitar", "Spanish"]),
    "jiwoo": ("KR", "Asia/Seoul", "1997-01-17",
              "Photographer and designer in Seoul.",
              ["Graphic Design", "Photography", "Korean"], ["Public Speaking", "English", "Cooking"]),
    "amara": ("NG", "Africa/Lagos", "1993-08-25",
              "Product manager in Lagos. I love teaching people to present with confidence.",
              ["Public Speaking", "Product Management", "Personal Finance"], ["Photography", "French", "Yoga"]),
    "hiroshi": ("JP", "Asia/Tokyo", "1962-03-14",
                "Retired engineer in Tokyo. Fixing radios, cooking for my grandchildren, and finally learning English properly.",
                ["Japanese", "Electronics", "Cooking"], ["English", "Guitar", "Photography"]),
    "priya": ("IN", "Asia/Kolkata", "1999-12-05",
              "Software engineer in Bangalore and part-time yoga teacher.",
              ["Python", "Yoga", "Machine Learning"], ["Spanish", "Piano", "Public Speaking"]),
    "lucas": ("BR", "America/Sao_Paulo", "1994-07-19",
              "Chef in Sao Paulo. Cooking is my job, music is my hobby.",
              ["Cooking", "Portuguese", "Baking"], ["Guitar", "English", "Excel"]),
    "sofia": ("DE", "Europe/Berlin", "2000-10-02",
              "Medical student in Berlin. I tutor biology and statistics, and want to learn languages before my exchange year.",
              ["German", "Statistics", "Biology"], ["Spanish", "Japanese", "Drawing"]),
    "omar": ("EG", "Africa/Cairo", "1988-05-28",
             "English teacher in Cairo.",
             ["English", "Arabic", "Teaching English as a Foreign Language"], ["Photography", "Python", "Chess"]),
    "chloe": ("FR", "Europe/Paris", "1996-03-09",
              "Illustrator in Paris. I draw every day and I want to learn to cook properly.",
              ["French", "Drawing", "Piano"], ["Cooking", "Korean", "Yoga"]),
    "noah": ("AU", "Australia/Sydney", "1991-01-30",
             "Accountant in Sydney who surfs before work.",
             ["Excel", "Personal Finance", "Surfing"], ["Japanese", "Guitar", "Public Speaking"]),
    "fatima": ("MA", "Africa/Casablanca", "1985-09-14",
               "I run a small bakery in Casablanca and teach French on weekends. I want to sell online, so I'm learning about marketing and photos. "
               "My kids keep telling me to learn Python too, maybe one day. If you want to learn to bake bread or practice your French, "
               "send me a message, I answer in the evenings after the bakery closes.",
               ["Baking", "French", "Arabic"], ["Digital Marketing", "Photography", "Python"]),
    # No country, timezone, bio or birthday: shows how the app looks when someone keeps their profile empty.
    "alex": (None, None, None, None,
             ["Guitar", "Music Theory", "Chess"], ["Spanish", "Cooking", "Statistics"]),
    "maria fernanda gonzalez": ("MX", "America/Mexico_City", "2004-02-22",
                                "University student in Mexico City with a long username.",
                                ["Spanish", "Salsa", "Mexican Cuisine"], ["English", "Python", "Photography", "Yoga"]),
}

# (teacher, learner, skill, requested by, scheduled in hours from now, status, who confirmed)
# "who confirmed" is only used for scheduled lessons in the past: one side has confirmed.
LESSONS = [
    # demo has to answer: mateo asked demo to teach him Python.
    ("demo", "mateo", "Python", "mateo", 48, "requested", None),
    # demo is waiting: demo asked carmen for a Spanish lesson.
    ("carmen", "demo", "Spanish", "demo", 72, "requested", None),
    # Accepted, in the future: one of demo's points is reserved.
    ("mateo", "demo", "Guitar", "demo", 24, "scheduled", None),
    # Accepted, time has passed, nobody confirmed: both get the "did it happen?" box.
    ("carmen", "demo", "Spanish", "carmen", -3, "scheduled", None),
    # Accepted, time has passed, the learner confirmed: demo still has to confirm.
    ("demo", "linh", "Excel", "linh", -26, "scheduled", "learner"),
    # Finished: demo earned a point from linh.
    ("demo", "linh", "Statistics", "linh", -120, "completed", None),
    # Cancelled: no points moved.
    ("jiwoo", "demo", "Graphic Design", "demo", 30, "cancelled", None),
    # broke's three accepted lessons hold all 3 of broke's points.
    ("priya", "broke", "Python", "broke", 20, "scheduled", None),
    ("chloe", "broke", "Piano", "broke", 44, "scheduled", None),
    ("lucas", "broke", "Cooking", "broke", 68, "scheduled", None),
    # A few finished lessons between others, so some people have more or fewer than 3 points.
    ("priya", "carmen", "Python", "carmen", -200, "completed", None),
    ("priya", "lucas", "Yoga", "lucas", -150, "completed", None),
    ("omar", "hiroshi", "English", "hiroshi", -90, "completed", None),
    ("amara", "noah", "Public Speaking", "noah", -60, "completed", None),
]

# (from, to, text, hours ago). Conversations show up in Messages for both people.
MESSAGES = [
    ("mateo", "demo", "Hi! I saw you teach Python. I want to automate my band's gig spreadsheet.", 50),
    ("demo", "mateo", "Sure, happy to help. And I'd love some guitar lessons in return!", 49),
    ("mateo", "demo", "Deal. I sent you a request for Python, and I accepted your guitar one.", 47),
    ("carmen", "demo", "Hola! Ready for our Spanish lesson? Did it go well for you?", 2),
    ("demo", "carmen", "It was great, gracias! I'll confirm it now.", 1),
    ("linh", "demo", "Thanks for the Excel session yesterday, I confirmed it on my side.", 20),
    ("demo", "linh", "Glad it helped! I'll confirm too.", 19),
    ("broke", "priya", "Looking forward to the Python lesson!", 10),
    ("priya", "broke", "Me too, see you then.", 9),
]


def seed_demo():
    """Add the demo people, skills, lessons and messages. Returns False if nobody was added.

    A person whose username or email is already taken is skipped and that account is left
    untouched; lessons and messages involving a skipped person are skipped too.
    """
    skills = {skill.name: skill for skill in Skill.query.all()}
    question = SecurityQuestion.query.order_by(SecurityQuestion.id).first()
    users = {}
    for name, (country, zone, born, bio, teaches, learns) in PEOPLE.items():
        email = f"{name}@demo.test"
        if User.query.filter(or_(User.username == name, User.email == email)).first():
            continue
        user = User(username=name, email=email, country_code=country,
                    timezone=zone, bio=bio, security_question_id=question.id, points=3, reserved_points=0,
                    date_of_birth=dt.date.fromisoformat(born) if born else None)
        user.set_password(PASSWORD)
        user.set_security_answer(SECURITY_ANSWER)
        db.session.add(user)
        db.session.flush()  # gives the user an id for the listings
        for kind, skill_names in (("teach", teaches), ("learn", learns)):
            for skill_name in skill_names:
                db.session.add(Listing(user_id=user.id, skill_id=skills[skill_name].id, type=kind))
        users[name] = user
    if not users:
        return False

    # Whole minutes, like times typed in the request form, so demo lessons can be matched exactly.
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    for teacher, learner, skill, requested_by, hours, status, confirmed in LESSONS:
        if not {teacher, learner} <= users.keys():
            continue
        when = now + dt.timedelta(hours=hours)
        lesson = Lesson(teacher_id=users[teacher].id, learner_id=users[learner].id,
                        skill_id=skills[skill].id, requested_by_id=users[requested_by].id,
                        scheduled_at=when, status=status, booking_key=str(uuid.uuid4()),
                        created_at=when - dt.timedelta(days=3))
        if status in ("scheduled", "completed"):
            lesson.accepted_at = when - dt.timedelta(days=2)
        # The learner's point is reserved once they commit: they asked, or they accepted.
        if status == "scheduled" or (status == "requested" and requested_by == learner):
            users[learner].reserved_points += 1
        if status == "scheduled" and confirmed == "learner":
            lesson.learner_confirmed_at = when + dt.timedelta(hours=1)
        if status == "completed":
            lesson.teacher_confirmed_at = lesson.learner_confirmed_at = when + dt.timedelta(hours=1)
            lesson.completed_at = lesson.learner_confirmed_at
            users[learner].points -= 1
            users[teacher].points += 1
        db.session.add(lesson)

    for sender, receiver, text, hours_ago in MESSAGES:
        if not {sender, receiver} <= users.keys():
            continue
        db.session.add(Message(sender_id=users[sender].id, receiver_id=users[receiver].id,
                               body=text, created_at=now - dt.timedelta(hours=hours_ago)))
    db.session.commit()
    return True

