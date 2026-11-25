"""A reboot renumbers APFS volumes; a persisted directory lease must survive it."""

import os
import shutil

import pytest

from workbench.fs_authority import (
    AuthorityError,
    capture_lease,
    identity_chain,
    lease_matches,
    verify_lease,
)


@pytest.fixture()
def tree(tmp_path):
    root = tmp_path / 'lease-root'
    root.mkdir()
    return root


def _chain(path):
    return [list(row) for row in identity_chain(path)]


def _renumber(rows, dev):
    out = []
    for path, _old, ino, mode in rows:
        out.append((path, dev, ino, mode))
    return out


def test_same_directory_passes(tree):
    lease = capture_lease(tree)
    assert verify_lease(tree, lease['chain']) == identity_chain(tree)


def test_reboot_dev_shift_is_accepted(tree):
    """All inodes kept, every device renumbered to one new value."""
    expected = _renumber(_chain(tree), dev=999)
    verify_lease(tree, expected, allow_dev_shift=True)


def test_renumbered_inode_is_still_rejected(tree):
    expected = _renumber(_chain(tree), dev=999)
    tampered = list(expected)
    tampered[0] = (tampered[0][0], tampered[0][1], tampered[0][2] + 1, tampered[0][3])
    with pytest.raises(AuthorityError):
        verify_lease(tree, tampered, allow_dev_shift=True)


def test_mixed_devices_are_rejected(tree):
    """A layout change that is not a pure renumbering is not a reboot."""
    expected = _renumber(_chain(tree), dev=999)
    tampered = list(expected)
    tampered[-1] = (tampered[-1][0], 888, tampered[-1][2], tampered[-1][3])
    with pytest.raises(AuthorityError):
        verify_lease(tree, tampered, allow_dev_shift=True)


def test_genuine_multi_volume_chain_is_accepted_after_renumber(tree, monkeypatch):
    """A directory that already spans two volumes keeps working after a reboot."""
    from workbench import fs_authority

    deep = tree / 'spanning'
    deep.mkdir()
    chain = _chain(deep)
    # Old world: the leaf sits on a second volume (a mount point).
    old_chain = list(chain)
    old_chain[-1] = (old_chain[-1][0], 777, old_chain[-1][2], old_chain[-1][3])
    # New world: both volumes renumbered, layout unchanged (leaf stays separate).
    new_chain = [(p, 2000, ino, mode) for (p, _d, ino, mode) in chain]
    new_chain[-1] = (new_chain[-1][0], 500, new_chain[-1][2], new_chain[-1][3])
    monkeypatch.setattr(fs_authority, 'identity_chain', lambda _p: new_chain)
    assert fs_authority.verify_lease(deep, old_chain, allow_dev_shift=True)


def test_strict_mode_still_rejects_dev_shift(tree):
    expected = _renumber(_chain(tree), dev=999)
    with pytest.raises(AuthorityError):
        verify_lease(tree, expected)


def test_dev_shift_requires_same_chain_length(tree):
    expected = _renumber(_chain(tree), dev=999)[:-1]
    with pytest.raises(AuthorityError):
        verify_lease(tree, expected, allow_dev_shift=True)


def test_lease_matches_tolerates_renumbering(tree):
    lease = capture_lease(tree)
    assert lease_matches(tree, lease)
    stale = dict(lease, chain=_renumber(lease['chain'], dev=1234))
    assert lease_matches(tree, stale)


def test_lease_matches_rejects_swapped_ancestor(tree):
    lease = capture_lease(tree)
    other = tree.parent / 'other-lease-root'
    other.mkdir(exist_ok=True)
    try:
        assert not lease_matches(other, lease)
    finally:
        shutil.rmtree(other)


def test_lease_matches_rejects_bad_input(tree):
    assert not lease_matches(tree, None)
    assert not lease_matches(tree, {})
    assert not lease_matches(tree, {'path': str(tree), 'chain': []})


def test_identity_chain_survives_renumber_helper_roundtrip(tree):
    rows = _chain(tree)
    shifted = _renumber(rows, dev=999)
    assert [(r[0], r[2], r[3]) for r in rows] == [(r[0], r[2], r[3]) for r in shifted]
