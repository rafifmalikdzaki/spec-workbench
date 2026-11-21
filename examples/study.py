"""Download-free grouped classification demonstration."""

import json
from collections import Counter
from statistics import mean


def split():
    observations = [
        (group, group % 2, 2 * (group % 2) + group / 30 + repeat / 10)
        for group in range(12)
        for repeat in range(3)
    ]
    return (
        [row for row in observations if row[0] < 8],
        [row for row in observations if row[0] >= 8],
    )


def fit_center(train):
    return mean(row[2] for row in train)


def evaluate(train, held_out):
    center = fit_center(train)
    centroids = {
        label: mean(value - center for _, actual, value in train if actual == label)
        for label in (0, 1)
    }
    groups = {}
    for group, label, value in held_out:
        prediction = min(centroids, key=lambda key: ((value - center - centroids[key]) ** 2, key))
        groups.setdefault(group, (label, Counter()))[1].update([prediction])
    correct = sum(
        label == min(counts, key=lambda key: (-counts[key], key))
        for label, counts in groups.values()
    )
    return {
        "classification": "synthetic",
        "group_accuracy": correct / len(groups),
        "held_out_groups": len(groups),
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(*split()), sort_keys=True))
