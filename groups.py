"""Logical disk groups and their presentation rules."""
import re
from uuid import uuid4

from collections_model import relative_name, uuid_string


GROUP_FIELDS = ('name', 'type', 'description', 'notes', 'publisher', 'platform', 'version')


def natural_key(value):
    """Case-folded filename order with contiguous numbers sorted numerically."""
    return tuple((1, int(part)) if part.isdecimal() else (0, part)
                 for part in re.split(r'(\d+)', str(value).casefold()))


def new_group(name, paths=(), *, group_id=None):
    return dict(id=group_id or str(uuid4()), name=name, expected=None,
                members=[dict(path=path, number=None, role='') for path in dict.fromkeys(paths)])


def validate_group(key, group):
    if not isinstance(group, dict) or group.get('id') != uuid_string(key):
        raise ValueError('Invalid group identity')
    if (not isinstance(group.get('name'), str) or not group['name'].strip()
            or any(not isinstance(group.get(field, ''), str) for field in GROUP_FIELDS)):
        raise ValueError('Invalid group properties')
    expected = group.get('expected')
    if expected is not None and (type(expected) is not int or not 1 <= expected <= 10000):
        raise ValueError('Expected disk count must be between 1 and 10000')
    if not isinstance(group.get('members'), list):
        raise ValueError('Invalid membership list')
    names, numbers = set(), set()
    for member in group['members']:
        if not isinstance(member, dict) or not isinstance(member.get('role'), str):
            raise ValueError('Invalid group member')
        name, number = member.get('path'), member.get('number')
        if name is not None:
            relative_name(name)
            if name in names:
                raise ValueError('A disk can appear once in each group')
            names.add(name)
        elif number is None:
            raise ValueError('A missing-volume placeholder needs a disk number')
        if number is not None:
            if type(number) is not int or not 1 <= number <= (expected or 10000) or number in numbers:
                raise ValueError('Invalid or duplicate disk number')
            numbers.add(number)


def group_members(group):
    """Return explicit members in user order, then infer empty expected slots."""
    members = group['members']
    assigned = {member['number'] for member in members}
    missing = range(1, (group.get('expected') or 0) + 1)
    return members + [dict(path=None, number=n, role='') for n in missing if n not in assigned]


def group_title(group):
    assigned = sum(member['path'] is not None for member in group['members'])
    expected = group.get('expected')
    if expected is None:
        return f'{group["name"]} ({assigned} disk{"s" if assigned != 1 else ""})'
    filled = sum(member['path'] is not None and member['number'] is not None
                 for member in group['members'])
    return f'{group["name"]} ({filled}/{expected})'


def matching_paths(groups, query):
    query = query.casefold()
    return {member['path'] for group in groups.values() if query in group['name'].casefold()
            for member in group['members'] if member['path'] is not None}
