import pytest

from app.search.fusion import reciprocal_rank_fusion


def test_single_ranking_keeps_order():
    assert [chunk_id for chunk_id, _ in reciprocal_rank_fusion([[3, 1, 2]])] == [3, 1, 2]


def test_shared_result_beats_first_in_one_ranking():
    results = dict(reciprocal_rank_fusion([[1, 2], [3, 4, 5, 6, 2]]))
    assert results[2] == pytest.approx(1 / 62 + 1 / 65)
    assert results[1] == pytest.approx(1 / 61)
    assert results[2] > results[1]


def test_empty_input():
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []


def test_k_changes_scores():
    assert reciprocal_rank_fusion([[1]], k=10)[0][1] == pytest.approx(1 / 11)
    assert reciprocal_rank_fusion([[1]], k=60)[0][1] == pytest.approx(1 / 61)
