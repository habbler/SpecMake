"""Executable specification over positive integer totals."""


def within(debit, credit, tolerance):
    return abs(debit - credit) <= tolerance
