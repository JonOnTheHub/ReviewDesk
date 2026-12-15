from evals.gold import load_gold


def test_gold_data_loads() -> None:
    reviews = load_gold()
    assert len(reviews) >= 1


def test_dup_groups_stay_in_one_split() -> None:
    reviews = load_gold()
    groups: dict[str, set[str]] = {}
    for review in reviews:
        if review.dup_group is not None:
            groups.setdefault(review.dup_group, set()).add(review.split)
    for splits in groups.values():
        assert len(splits) == 1


def test_gold_set_is_big_enough_to_evaluate() -> None:
    reviews = load_gold()
    assert len(reviews) >= 150
    test = [r for r in reviews if r.split == "test"]
    assert sum(r.safety_flag for r in test) >= 20
    assert sum(not r.safety_flag for r in test) >= 20
