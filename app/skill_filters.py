"""Skill dropdown options shared by one-way and two-way matching pages."""

from collections import defaultdict


def skill_filter_groups(categories, listings, selected, allowed_skills=None):
    """Group available skills and distinct-person counts for a dropdown.

    Keep selected skills available even when their last listing disappears, so
    people can still deselect them. My Profile can limit options to saved skills.
    """
    people_per_skill = defaultdict(set)
    for listing in listings:
        people_per_skill[listing.skill.name].add(listing.user_id)

    groups = []
    for category in categories:
        skills = []
        for skill in category.skills:
            if skill.name not in people_per_skill and skill.name not in selected:
                continue
            if allowed_skills is not None and skill.name not in allowed_skills:
                continue
            count = len(people_per_skill.get(skill.name, ()))
            skills.append((skill.name, count))
        if skills:
            groups.append((category.name, skills))
    return groups
