"""Offline review example. All six paper labels are fictional."""
from collections import Counter


def check():
    first = ["P01", "P02", "P03"]
    second = ["P03", "P04", "P05"]
    counts = Counter(first + second)
    duplicates = sorted(key for key, n in counts.items() if n > 1)
    print(f"Batch A = {len(first)}    Batch B = {len(second)}    Total = {counts.total()}")
    print(f"Unique papers = {len(counts)}    Duplicate = {', '.join(duplicates)}")
    if len(counts) != 5 or duplicates != ["P03"]:
        raise SystemExit("Unexpected paper count or duplicate")
    return counts.total(), len(counts), duplicates


if __name__ == "__main__":
    check()
