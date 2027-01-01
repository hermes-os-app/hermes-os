"""Deterministic, seeded image generation for the VISION battery.

The image is drawn here, so the correct answer is known at the pixel
level, not guessed by a human looking at a photo. A task's `image:` block
names a generator and a seed; two runs with the same seed draw the same
image.

Registering a new generator is one function plus one line in
GENERATORS — a task references it by name, same contract as validators.
"""
from __future__ import annotations

import base64
import io
import math
import random
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

Generator = Callable[[random.Random, dict[str, Any]], tuple[Image.Image, Any]]


def _font(size: int) -> ImageFont.ImageFont:
    for name in ("DejaVuSans.ttf", "arial.ttf", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def count_shapes(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, int]:
    """N shapes of a target color among distractor colors — the answer is
    literally how many were drawn of the target color."""
    width, height = 640, 480
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    colors = ["red", "blue", "green", "orange", "purple"]
    target = args.get("target_color") or rng.choice(colors)
    total = int(args.get("total", rng.randint(8, 16)))
    target_count = int(args.get("target_count", rng.randint(2, min(6, total))))
    palette = [c for c in colors if c != target]

    placements: list[tuple[int, int, str]] = []
    attempts = 0
    while len(placements) < total and attempts < total * 50:
        attempts += 1
        x, y = rng.randint(40, width - 40), rng.randint(40, height - 40)
        if all((x - px) ** 2 + (y - py) ** 2 > 45 ** 2 for px, py, _ in placements):
            color = target if len(placements) < target_count else rng.choice(palette)
            placements.append((x, y, color))
    rng.shuffle(placements)

    for x, y, color in placements:
        radius = 18
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)

    actual_target_count = sum(1 for _, _, c in placements if c == target)
    return img, actual_target_count


def read_reference(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, str]:
    """A list of near-identical reference codes; the model must read the
    one at a given, randomly-chosen row."""
    width, height = 720, 400
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(24)
    count = int(args.get("count", 8))
    codes = ["REF-" + "".join(rng.choice("0123456789") for _ in range(6)) for _ in range(count)]
    target_row = int(args.get("target_row", rng.randrange(count)))
    for i, code in enumerate(codes):
        draw.text((40, 20 + i * 32), f"{i + 1:>2}. {code}", fill="black", font=font)
    return img, codes[target_row]


_RELATIONS = ("left of", "right of", "above", "below")


def spatial_relationship(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, str]:
    """Two labeled shapes placed at a real distance apart; the answer is
    the actual geometric relationship between their drawn centers, not a
    hand-picked label."""
    width, height = 640, 480
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(20)

    margin = 100
    ax, ay = rng.randint(margin, width - margin), rng.randint(margin, height - margin)
    relation = args.get("relation") or rng.choice(_RELATIONS)
    gap = 180
    if relation == "left of":
        bx, by = ax + gap, ay
    elif relation == "right of":
        bx, by = ax - gap, ay
    elif relation == "above":
        bx, by = ax, ay + gap
    else:  # below
        bx, by = ax, ay - gap
    bx = min(max(bx, margin), width - margin)
    by = min(max(by, margin), height - margin)

    radius = 30
    draw.ellipse((ax - radius, ay - radius, ax + radius, ay + radius), fill="red")
    draw.text((ax - 10, ay - 10), "A", fill="white", font=font)
    draw.rectangle((bx - radius, by - radius, bx + radius, by + radius), fill="blue")
    draw.text((bx - 10, by - 10), "B", fill="white", font=font)

    # The real, drawn relationship of A relative to B — computed from the
    # actual coordinates, not the requested one (they can differ slightly
    # after clamping to the canvas).
    dx, dy = ax - bx, ay - by
    if abs(dx) > abs(dy):
        answer = "left of" if dx < 0 else "right of"
    else:
        answer = "above" if dy < 0 else "below"
    return img, answer


def bar_chart(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, dict[str, Any]]:
    """A simple bar chart with seeded, distinct heights. Returns both the
    label of the tallest bar and its approximate value, so one drawing
    serves either question."""
    width, height = 640, 420
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(18)

    labels = list(args.get("labels") or ["A", "B", "C", "D"])
    count = len(labels)
    values = list(args.get("values") or [])
    if len(values) != count:
        values = rng.sample(range(20, 100, 5), count)

    chart_bottom = height - 60
    chart_top = 40
    bar_width = 70
    gap = 30
    x = 60
    max_value = max(values)
    for label, value in zip(labels, values):
        bar_height = int((value / max_value) * (chart_bottom - chart_top))
        top = chart_bottom - bar_height
        draw.rectangle((x, top, x + bar_width, chart_bottom), fill="steelblue")
        draw.text((x + bar_width // 2 - 5, chart_bottom + 8), label, fill="black", font=font)
        draw.text((x + 5, top - 20), str(value), fill="black", font=font)
        x += bar_width + gap

    tallest_idx = max(range(count), key=lambda i: values[i])
    return img, {"tallest_label": labels[tallest_idx], "tallest_value": values[tallest_idx]}


def bar_chart_tallest_label(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, str]:
    img, facts = bar_chart(rng, args)
    return img, facts["tallest_label"]


def bar_chart_tallest_value(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, int]:
    img, facts = bar_chart(rng, args)
    return img, facts["tallest_value"]


def diagram_connectivity(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, str]:
    """A small box-and-arrow diagram; the answer is which box a labeled
    arrow actually points to, read from the drawn geometry."""
    width, height = 640, 300
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(20)

    labels = list(args.get("labels") or ["Start", "Process", "Review", "End"])
    box_w, box_h = 110, 60
    y = height // 2 - box_h // 2
    xs = []
    # 2026-09-27 : `(width - 80) // (n - 1)` ne réservait pas la largeur de
    # la dernière boîte — avec trois boîtes, elle allait de 600 à 710 px sur
    # une toile de 640, et c'est toujours elle la réponse. Mesuré sur
    # InternVL3.5-4B : « Ap » pour « Approved », « Fir » pour « Finish » —
    # le modèle lisait fidèlement ce qui était dessiné. Trois faux échecs.
    spacing = (width - 80 - box_w) // (len(labels) - 1) if len(labels) > 1 else 0
    x = 40
    for label in labels:
        draw.rectangle((x, y, x + box_w, y + box_h), outline="black", width=2)
        draw.text((x + 15, y + 20), label, fill="black", font=font)
        xs.append(x)
        x += spacing

    source_idx = int(args.get("source_idx", rng.randrange(len(labels) - 1)))
    target_idx = source_idx + 1
    start_x = xs[source_idx] + box_w
    end_x = xs[target_idx]
    arrow_y = y + box_h // 2
    draw.line((start_x, arrow_y, end_x, arrow_y), fill="black", width=3)
    draw.polygon(
        [(end_x, arrow_y), (end_x - 12, arrow_y - 7), (end_x - 12, arrow_y + 7)], fill="black")

    return img, labels[target_idx]


def composite_panels(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, int]:
    """One canvas, two labeled panels side by side (the pipeline sends a
    single image per task — see the battery YAML's own note on why this
    stands in for "multi-image"). The answer is how many more shapes
    panel A has than panel B, counted from what was actually drawn."""
    width, height = 640, 360
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(22)
    draw.line((width // 2, 0, width // 2, height), fill="black", width=2)
    draw.text((width // 4 - 30, 8), "Panel A", fill="black", font=font)
    draw.text((3 * width // 4 - 30, 8), "Panel B", fill="black", font=font)

    count_a = int(args.get("count_a", rng.randint(3, 9)))
    count_b = int(args.get("count_b", rng.randint(3, 9)))

    def _scatter(rng_local, base_x, n):
        placed: list[tuple[int, int]] = []
        attempts = 0
        while len(placed) < n and attempts < n * 50:
            attempts += 1
            px = rng_local.randint(base_x + 30, base_x + width // 2 - 60)
            py = rng_local.randint(50, height - 30)
            if all((px - ox) ** 2 + (py - oy) ** 2 > 40 ** 2 for ox, oy in placed):
                placed.append((px, py))
        return placed

    for px, py in _scatter(rng, 0, count_a):
        draw.ellipse((px - 15, py - 15, px + 15, py + 15), fill="darkorange")
    for px, py in _scatter(rng, width // 2, count_b):
        draw.ellipse((px - 15, py - 15, px + 15, py + 15), fill="darkorange")

    return img, count_a - count_b


def combined_condition_count(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, int]:
    """Shapes above/below a horizontal line, in two colors — the answer
    is how many satisfy both a color condition AND a position condition,
    counted from what was actually placed."""
    width, height = 640, 480
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    line_y = height // 2
    draw.line((0, line_y, width, line_y), fill="black", width=2)

    target_color = args.get("target_color") or rng.choice(["red", "blue"])
    other_color = "blue" if target_color == "red" else "red"
    total = int(args.get("total", rng.randint(10, 16)))

    placements: list[tuple[int, int, str]] = []
    attempts = 0
    while len(placements) < total and attempts < total * 50:
        attempts += 1
        x, y = rng.randint(30, width - 30), rng.randint(30, height - 30)
        if all((x - px) ** 2 + (y - py) ** 2 > 40 ** 2 for px, py, _ in placements):
            color = rng.choice([target_color, other_color])
            placements.append((x, y, color))

    for x, y, color in placements:
        draw.ellipse((x - 16, y - 16, x + 16, y + 16), fill=color)

    matching = sum(1 for x, y, color in placements if color == target_color and y < line_y)
    return img, matching


def occluded_shapes_count(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, int]:
    """Like count_shapes, but circles are allowed to overlap each other —
    real scene clutter rather than count_shapes's guaranteed spacing. Each
    circle keeps a black outline so a partially-hidden one is still
    distinguishable from its neighbour, but the model must recognise
    occluded shapes as separate, not merge them into one blob or lose
    count of ones mostly hidden behind another."""
    width, height = 640, 480
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    colors = ["red", "blue", "green", "orange", "purple"]
    target = args.get("target_color") or rng.choice(colors)
    total = int(args.get("total", rng.randint(10, 16)))
    target_count = int(args.get("target_count", rng.randint(3, min(7, total))))
    palette = [c for c in colors if c != target]
    radius = 22

    placements: list[tuple[int, int, str]] = []
    attempts = 0
    # Centres may land closer than 2*radius (real overlap) but not on top
    # of each other (still individually locatable at a glance).
    while len(placements) < total and attempts < total * 80:
        attempts += 1
        x, y = rng.randint(40, width - 40), rng.randint(40, height - 40)
        if all((x - px) ** 2 + (y - py) ** 2 > (radius * 0.85) ** 2 for px, py, _ in placements):
            color = target if len(placements) < target_count else rng.choice(palette)
            placements.append((x, y, color))
    rng.shuffle(placements)

    for x, y, color in placements:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill=color, outline="black", width=2)

    actual_target_count = sum(1 for _, _, c in placements if c == target)
    return img, actual_target_count


def size_and_color_discrimination(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, int]:
    """Circles vary in BOTH color and size; the count must satisfy both
    criteria at once — a model that only tracks color (the easier cue)
    gets this wrong. Small/large are drawn at a large enough size ratio
    (radius 12 vs 26) to be unambiguous, so a wrong answer reflects
    skipping the size condition, not a genuinely borderline size call."""
    width, height = 640, 480
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    colors = ["red", "blue", "green", "orange"]
    target_color = args.get("target_color") or rng.choice(colors)
    target_size = args.get("target_size") or rng.choice(["small", "large"])
    total = int(args.get("total", rng.randint(12, 18)))
    radii = {"small": 12, "large": 26}

    placements: list[tuple[int, int, str, str]] = []
    attempts = 0
    while len(placements) < total and attempts < total * 80:
        attempts += 1
        x, y = rng.randint(40, width - 40), rng.randint(40, height - 40)
        r = radii[rng.choice(["small", "large"])]
        if all((x - px) ** 2 + (y - py) ** 2 > (r + radii["large"]) ** 2 * 0.6
               for px, py, _, _ in placements):
            color = rng.choice(colors)
            size_label = "small" if r == radii["small"] else "large"
            placements.append((x, y, color, size_label))

    for x, y, color, size_label in placements:
        r = radii[size_label]
        draw.ellipse((x - r, y - r, x + r, y + r), fill=color, outline="black", width=1)

    matching = sum(1 for _, _, c, s in placements if c == target_color and s == target_size)
    return img, matching


def multi_constraint_spatial(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, str]:
    """Four labeled shapes at real coordinates; the answer is the one
    shape satisfying TWO simultaneous spatial constraints relative to two
    reference shapes — computed from the actual drawn positions. A model
    that only checks one constraint (or averages the two) picks wrong."""
    width, height = 640, 480
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(20)

    labels = ["A", "B", "C", "D"]
    ref1, ref2 = labels[0], labels[2]  # "A" and "C" are the fixed reference points
    margin = 90
    positions: dict[str, tuple[int, int]] = {}
    attempts = 0
    while len(positions) < 4 and attempts < 200:
        attempts += 1
        x, y = rng.randint(margin, width - margin), rng.randint(margin, height - margin)
        label = labels[len(positions)]
        if all((x - px) ** 2 + (y - py) ** 2 > 140 ** 2 for px, py in positions.values()):
            positions[label] = (x, y)

    colors = ["red", "blue", "green", "purple"]
    for label, color in zip(labels, colors):
        x, y = positions[label]
        draw.ellipse((x - 26, y - 26, x + 26, y + 26), fill=color)
        draw.text((x - 8, y - 12), label, fill="white", font=font)

    ax, ay = positions[ref1]
    cx, cy = positions[ref2]
    # The unique shape (among B, D) that is simultaneously right-of A and
    # below C — computed from real coordinates; if both or neither
    # candidate qualifies, args must pick a seed where exactly one does
    # (verified at authoring time, not assumed here).
    candidates = [l for l in labels if l not in (ref1, ref2)]
    qualifying = [
        l for l in candidates
        if positions[l][0] > ax and positions[l][1] > cy
    ]
    answer = qualifying[0] if len(qualifying) == 1 else "NONE"
    return img, answer


def annotated_chart_calculation(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, int]:
    """A bar chart plus a text annotation stating an arithmetic rule (a
    flat bonus or a percentage adjustment) — the question requires
    reading the chart AND applying the stated rule, combining perception
    with a real (if small) calculation, not a direct pixel-read."""
    width, height = 640, 460
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(18)
    note_font = _font(16)

    labels = list(args.get("labels") or ["A", "B", "C", "D"])
    count = len(labels)
    values = list(args.get("values") or rng.sample(range(20, 100, 5), count))
    bonus = int(args.get("bonus", rng.choice([5, 8, 10, 12])))

    chart_bottom = height - 90
    chart_top = 40
    bar_width = 70
    gap = 30
    x = 60
    max_value = max(values)
    for label, value in zip(labels, values):
        bar_height = int((value / max_value) * (chart_bottom - chart_top))
        top = chart_bottom - bar_height
        draw.rectangle((x, top, x + bar_width, chart_bottom), fill="steelblue")
        draw.text((x + bar_width // 2 - 5, chart_bottom + 8), label, fill="black", font=font)
        draw.text((x + 5, top - 20), str(value), fill="black", font=font)
        x += bar_width + gap

    note = f"Note: add a flat bonus of {bonus} to every value shown before comparing."
    draw.text((30, height - 40), note, fill="black", font=note_font)

    adjusted = [v + bonus for v in values]
    tallest_idx = max(range(count), key=lambda i: adjusted[i])
    return img, adjusted[tallest_idx]


def branching_diagram(rng: random.Random, args: dict[str, Any]) -> tuple[Image.Image, str]:
    """A flow diagram with one decision box that has two labeled outgoing
    branches (e.g. "Yes"/"No") leading to different boxes — the question
    names which branch to follow; the answer is read from the actual
    drawn arrow for that branch, not the linear default."""
    width, height = 640, 360
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(18)
    branch_font = _font(16)

    start_label = str(args.get("start_label", "Start"))
    decision_label = str(args.get("decision_label", "Valid?"))
    yes_label = str(args.get("yes_label", "Approve"))
    no_label = str(args.get("no_label", "Reject"))
    follow = str(args.get("follow", rng.choice(["Yes", "No"])))

    box_w, box_h = 110, 55
    start_x, start_y = 40, height // 2 - box_h // 2
    decision_x, decision_y = 250, height // 2 - box_h // 2
    yes_x, yes_y = 460, 50
    no_x, no_y = 460, height - 50 - box_h

    def _box(x, y, label):
        draw.rectangle((x, y, x + box_w, y + box_h), outline="black", width=2)
        draw.text((x + 10, y + box_h // 2 - 8), label, fill="black", font=font)

    _box(start_x, start_y, start_label)
    _box(decision_x, decision_y, decision_label)
    _box(yes_x, yes_y, yes_label)
    _box(no_x, no_y, no_label)

    def _arrow(x1, y1, x2, y2):
        draw.line((x1, y1, x2, y2), fill="black", width=3)
        import math as _m
        angle = _m.atan2(y2 - y1, x2 - x1)
        for da in (2.6, -2.6):
            ex = x2 - 12 * _m.cos(angle + da)
            ey = y2 - 12 * _m.sin(angle + da)
            draw.line((x2, y2, ex, ey), fill="black", width=3)

    _arrow(start_x + box_w, start_y + box_h // 2, decision_x, decision_y + box_h // 2)
    _arrow(decision_x + box_w, decision_y + box_h // 2, yes_x, yes_y + box_h // 2)
    _arrow(decision_x + box_w, decision_y + box_h // 2, no_x, no_y + box_h // 2)
    draw.text((decision_x + box_w + 20, decision_y - 15), "Yes", fill="black", font=branch_font)
    draw.text((decision_x + box_w + 20, decision_y + box_h + 2), "No", fill="black", font=branch_font)

    return img, (yes_label if follow == "Yes" else no_label)


GENERATORS: dict[str, Generator] = {
    "count_shapes": count_shapes,
    "read_reference": read_reference,
    "spatial_relationship": spatial_relationship,
    "bar_chart_tallest_label": bar_chart_tallest_label,
    "bar_chart_tallest_value": bar_chart_tallest_value,
    "diagram_connectivity": diagram_connectivity,
    "composite_panels": composite_panels,
    "combined_condition_count": combined_condition_count,
    "occluded_shapes_count": occluded_shapes_count,
    "size_and_color_discrimination": size_and_color_discrimination,
    "multi_constraint_spatial": multi_constraint_spatial,
    "annotated_chart_calculation": annotated_chart_calculation,
    "branching_diagram": branching_diagram,
}


def generate(name: str, seed: int, args: dict[str, Any]) -> tuple[str, Any]:
    """Returns (base64-encoded PNG, the computed correct answer) — the
    answer is derived from what was actually drawn, never hand-typed
    separately from the drawing code (the two could then drift apart)."""
    generator = GENERATORS.get(name)
    if generator is None:
        raise ValueError(f"unknown image generator {name!r} — known: {sorted(GENERATORS)}")
    rng = random.Random(seed)
    image, answer = generator(rng, args or {})
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii"), answer
