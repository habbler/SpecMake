def post(debit, credit):
    return "OK" if abs(debit - credit) <= 1 else "UNBALANCED"
