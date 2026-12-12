from addon.engine.apart import choose_group, group_tag, groups_of, kept_apart


def test_groups_are_read_from_tags_case_insensitively():
    assert groups_of(["leech", "CardDoctor::apart::12", "carddoctor::APART::7"]) == {"12", "7"}
    assert groups_of(["CardDoctor::apart::"]) == set()


def test_new_group_named_after_smallest_note():
    assert choose_group([30, 10, 20], {}) == "10"


def test_joining_an_existing_group():
    tags = {1: [group_tag("5")], 2: []}
    assert choose_group([1, 2], tags) == "5"


def test_kept_apart():
    assert kept_apart([group_tag("5")], ["x", group_tag("5")])
    assert not kept_apart([group_tag("5")], [group_tag("6")])
