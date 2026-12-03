"""DELIBERATELY FAILING (spec §20): proves CI goes red and branch protection blocks the merge.
This branch is never merged; the PR is closed and the branch deleted afterwards."""


def test_this_fails_on_purpose():
    assert 1 + 1 == 3
