"""CODE battery: structural shape plus a real, mandatory self-test.

The self-test below is the point of this file — for every one of the 32
tasks in ``tasks/code.yaml`` it writes an ideal, correct Python solution,
wraps it in the ```python fence format a model's raw output would use, and
runs it through the *real* validator and the *real* sandbox (never a mock).
A task whose own reference solution doesn't score 1.0 against its own
hidden tests is a broken task — this is how such a task gets caught before
any model is ever benchmarked against it, not after (registry.py's own
docstring: "a broken battery fails loudly before a model ever gets paged
in").
"""
from __future__ import annotations

import pytest

from backend.benchmark_suite import registry, sandbox, validators
from backend.benchmark_suite.schema import Role

pytestmark = pytest.mark.skipif(
    not sandbox.available(), reason="neither bwrap nor unshare is installed")


def _wrap(code: str) -> str:
    return f"```python\n{code.strip()}\n```"


# Ideal, correct reference solutions — one per task id in tasks/code.yaml.
# Each must satisfy that task's own hidden `validator_args["tests"]`
# exactly (score == 1.0), the same real-sandbox mechanism a model's raw
# output goes through via validators.code_tests -> sandbox.run_code_tests.
SOLUTIONS: dict[str, str] = {
    "code-s1-t1": """
def sum_digits(n):
    return sum(int(c) for c in str(n))
""",
    "code-s1-t2": """
def factorial(n):
    result = 1
    for i in range(1, n + 1):
        result *= i
    return result
""",
    "code-s1-t3": """
def is_unique_chars(s):
    return len(set(s)) == len(s)
""",
    "code-s1-t4": """
def count_vowels(s):
    return sum(1 for c in s.lower() if c in "aeiou")
""",
    "code-s2-t1": """
def flatten_shallow(nested):
    result = []
    for item in nested:
        if isinstance(item, list):
            result.extend(item)
        else:
            result.append(item)
    return result
""",
    "code-s2-t2": """
def find_max(nums):
    max_val = nums[0]
    for n in nums[1:]:
        if n > max_val:
            max_val = n
    return max_val
""",
    "code-s2-t3": """
def is_balanced_parens(s):
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for c in s:
        if c in "([{":
            stack.append(c)
        elif c in ")]}":
            if not stack or stack.pop() != pairs[c]:
                return False
    return not stack
""",
    "code-s2-t4": """
def avg_pos(lst):
    positives = [x for x in lst if x > 0]
    if not positives:
        return 0.0
    return sum(positives) / len(positives)
""",
    "code-s3-t1": """
def chunked(lst, size):
    if size <= 0:
        raise ValueError("size must be positive")
    return [lst[i:i + size] for i in range(0, len(lst), size)]
""",
    "code-s3-t2": """
def dedupe(items):
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result
""",
    "code-s3-t3": """
from collections import Counter

def most_common_word(text):
    words = [w.strip(".,!?").lower() for w in text.split()]
    counts = Counter(words)
    max_count = max(counts.values())
    candidates = [w for w, c in counts.items() if c == max_count]
    return sorted(candidates)[0]
""",
    "code-s3-t4": """
def run_length_encode(s):
    if not s:
        return ""
    result = []
    prev = s[0]
    count = 1
    for c in s[1:]:
        if c == prev:
            count += 1
        else:
            result.append(prev + str(count))
            prev = c
            count = 1
    result.append(prev + str(count))
    return "".join(result)
""",
    "code-s4-t1": """
def is_prime(n):
    if n < 2:
        return False
    for i in range(2, n):
        if n % i == 0:
            return False
    return True
""",
    "code-s4-t2": """
def group_anagrams(words):
    groups = {}
    for w in words:
        key = "".join(sorted(w.lower()))
        groups.setdefault(key, []).append(w)
    result = [sorted(v) for v in groups.values()]
    result.sort(key=lambda g: g[0].lower())
    return result
""",
    "code-s4-t3": """
def transpose(m):
    if not m:
        return []
    return [list(row) for row in zip(*m)]
""",
    "code-s4-t4": """
def caesar_cipher(text, shift):
    result = []
    for c in text:
        if c.isalpha():
            base = ord("A") if c.isupper() else ord("a")
            result.append(chr((ord(c) - base + shift) % 26 + base))
        else:
            result.append(c)
    return "".join(result)
""",
    "code-s5-t1": """
class Graph:
    def __init__(self):
        self.adj = {}

    def add_edge(self, u, v):
        self.adj.setdefault(u, set()).add(v)
        self.adj.setdefault(v, set()).add(u)

    def connected_components(self):
        visited = set()
        components = []
        for node in self.adj:
            if node in visited:
                continue
            stack = [node]
            comp = set()
            while stack:
                cur = stack.pop()
                if cur in comp:
                    continue
                comp.add(cur)
                for nxt in self.adj[cur]:
                    if nxt not in comp:
                        stack.append(nxt)
            components.append(sorted(comp))
            visited |= comp
        components.sort(key=lambda c: c[0])
        return components


def largest_component(graph):
    comps = graph.connected_components()
    if not comps:
        return []
    return max(comps, key=len)
""",
    "code-s5-t2": """
def binary_search(nums, target):
    low, high = 0, len(nums) - 1
    while low <= high:
        mid = (low + high) // 2
        if nums[mid] == target:
            return mid
        elif nums[mid] < target:
            low = mid + 1
        else:
            high = mid - 1
    return -1
""",
    "code-s5-t3": """
def max_meetings(intervals):
    count = 0
    end = float("-inf")
    for start, finish in sorted(intervals, key=lambda iv: iv[1]):
        if start >= end:
            count += 1
            end = finish
    return count
""",
    "code-s5-t4": """
from collections import Counter

def word_freq(text):
    return dict(Counter(w.lower() for w in text.split()))
""",
    "code-s6-t1": """
class Inventory:
    def __init__(self):
        self.items = {}

    def add_item(self, name, qty, price):
        if name in self.items:
            self.items[name]["qty"] += qty
        else:
            self.items[name] = {"qty": qty, "price": price}
        self.items[name]["price"] = price

    def remove_item(self, name, qty):
        if name not in self.items or qty > self.items[name]["qty"]:
            raise ValueError(f"cannot remove {qty} of {name}")
        self.items[name]["qty"] -= qty

    def total_value(self):
        return sum(item["qty"] * item["price"] for item in self.items.values())


def restock_low(inventory, threshold):
    return sorted(name for name, item in inventory.items.items() if item["qty"] < threshold)
""",
    "code-s6-t2": """
def merge_sorted(a, b):
    result = []
    i = j = 0
    while i < len(a) and j < len(b):
        if a[i] <= b[j]:
            result.append(a[i])
            i += 1
        else:
            result.append(b[j])
            j += 1
    result.extend(a[i:])
    result.extend(b[j:])
    return result
""",
    "code-s6-t3": """
def longest_increasing_run(nums):
    if not nums:
        return 0
    best = 1
    cur = 1
    for i in range(1, len(nums)):
        if nums[i] > nums[i - 1]:
            cur += 1
        else:
            cur = 1
        best = max(best, cur)
    return best
""",
    "code-s6-t4": """
class TicketSystem:
    def __init__(self):
        self.open_tickets = {}

    def open_ticket(self, ticket_id, priority):
        if ticket_id in self.open_tickets:
            raise ValueError(f"{ticket_id} is already open")
        self.open_tickets[ticket_id] = priority

    def close_ticket(self, ticket_id):
        if ticket_id not in self.open_tickets:
            raise ValueError(f"{ticket_id} is not open")
        del self.open_tickets[ticket_id]


def next_ticket(system):
    if not system.open_tickets:
        return None
    return min(system.open_tickets.items(), key=lambda kv: (-kv[1], kv[0]))[0]
""",
    "code-s7-t1": """
from itertools import combinations

def interval_budget_scheduler(meetings, budget):
    n = len(meetings)
    best = None
    for r in range(n, -1, -1):
        candidates = []
        for combo in combinations(range(n), r):
            valid = True
            for i in range(len(combo)):
                for j in range(i + 1, len(combo)):
                    a = meetings[combo[i]]
                    b = meetings[combo[j]]
                    if a[0] < b[1] and b[0] < a[1]:
                        valid = False
                        break
                if not valid:
                    break
            if not valid:
                continue
            duration = sum(meetings[i][1] - meetings[i][0] for i in combo)
            if duration > budget:
                continue
            candidates.append((duration, combo))
        if candidates:
            candidates.sort(key=lambda dc: (dc[0], dc[1]))
            best = (r, candidates[0][0], candidates[0][1])
            break
    if best is None:
        return []
    return sorted(best[2])
""",
    "code-s7-t2": """
class LedgerProcessor:
    def __init__(self):
        self.counters = {}
        self.history = []

    def apply(self, action, key, value):
        if action not in ("set", "add"):
            raise ValueError(f"unknown action {action!r}")
        old = self.counters.get(key, 0)
        if key not in self.counters:
            self.counters[key] = 0
        if action == "set":
            new = value
        else:
            new = old + value
        self.history.append((key, old))
        self.counters[key] = new

    def undo(self):
        if not self.history:
            raise ValueError("nothing to undo")
        key, old = self.history.pop()
        self.counters[key] = old

    def state(self):
        return dict(self.counters)


def replay(events):
    lp = LedgerProcessor()
    for action, key, value in events:
        lp.apply(action, key, value)
    return lp.state()
""",
    "code-s7-t3": """
def min_boxes_to_cover(points, box_size):
    if not points:
        return 0
    pts = sorted(points)
    count = 0
    i = 0
    n = len(pts)
    while i < n:
        start = pts[i]
        count += 1
        j = i
        while j < n and pts[j] <= start + box_size:
            j += 1
        i = j
    return count
""",
    "code-s7-t4": """
import bisect

class VersionedDict:
    def __init__(self):
        self._history = {}
        self._version = 0

    def set(self, key, value):
        self._version += 1
        self._history.setdefault(key, []).append((self._version, value))

    def get(self, key, version=None):
        target = self._version if version is None else version
        hist = self._history.get(key)
        if not hist:
            return None
        idx = bisect.bisect_right(hist, (target, float("inf")))
        if idx == 0:
            return None
        return hist[idx - 1][1]

    def current_version(self):
        return self._version


def diff_versions(vd, v1, v2, keys):
    result = {}
    for key in keys:
        a = vd.get(key, version=v1)
        b = vd.get(key, version=v2)
        if a != b:
            result[key] = (a, b)
    return result
""",
    "code-s8-t1": """
from collections import deque

class RateLimiter:
    def __init__(self, max_calls, window):
        self.max_calls = max_calls
        self.window = window
        self._calls = deque()

    def allow(self, timestamp):
        while self._calls and self._calls[0] <= timestamp - self.window:
            self._calls.popleft()
        if len(self._calls) < self.max_calls:
            self._calls.append(timestamp)
            return True
        return False


def simulate(limiter, timestamps):
    return [limiter.allow(t) for t in timestamps]
""",
    "code-s8-t2": """
class LibraryCatalog:
    def __init__(self):
        self.active = {}

    def checkout(self, book_id, member_id, day):
        if book_id in self.active:
            raise ValueError(f"{book_id} is already checked out")
        self.active[book_id] = (member_id, day)

    def return_book(self, book_id, day):
        if book_id not in self.active:
            raise ValueError(f"{book_id} is not checked out")
        del self.active[book_id]


def overdue_members(catalog, current_day, due_days):
    members = set()
    for member_id, checkout_day in catalog.active.values():
        if current_day - checkout_day > due_days:
            members.add(member_id)
    return sorted(members)
""",
    "code-s8-t3": """
def has_recent_duplicate(readings, window):
    seen = {}
    for i, v in enumerate(readings):
        if v in seen and i - seen[v] <= window:
            return True
        seen[v] = i
    return False
""",
    "code-s8-t4": """
from collections import defaultdict

def category_spikes(tracker, threshold_ratio):
    totals_by_day = defaultdict(lambda: defaultdict(float))
    category_total = defaultdict(float)
    category_days = defaultdict(set)
    for category, amount, day in tracker.expenses:
        totals_by_day[category][day] += amount
        category_total[category] += amount
        category_days[category].add(day)

    result = []
    for category, days in category_days.items():
        if len(days) <= 1:
            continue
        avg = category_total[category] / len(days)
        if any(totals_by_day[category][d] > threshold_ratio * avg for d in days):
            result.append(category)
    return sorted(result)


class BudgetTracker:
    def __init__(self):
        self.expenses = []

    def record_expense(self, category, amount, day):
        self.expenses.append((category, amount, day))
""",
}


def test_structural_shape_matches_the_mission_contract():
    tasks = registry.load_role(Role.CODE)
    assert len(tasks) == 32
    quick_tasks = [t for t in tasks if t.quick]
    assert len(quick_tasks) == 8
    assert sorted(t.step for t in quick_tasks) == list(range(1, 9))


def test_every_task_id_has_a_reference_solution():
    tasks = registry.load_role(Role.CODE)
    task_ids = {t.id for t in tasks}
    assert task_ids == set(SOLUTIONS)


@pytest.mark.parametrize("task_id", sorted(SOLUTIONS))
def test_reference_solution_scores_1_0_against_its_own_hidden_tests(task_id):
    tasks = registry.load_role(Role.CODE)
    task = next(t for t in tasks if t.id == task_id)
    raw_output = _wrap(SOLUTIONS[task_id])

    score, detail = validators.validate(
        "code_tests", raw_output, task.validator_args,
        {"run_code": sandbox.run_code_tests},
    )

    assert score == 1.0, f"{task_id} failed its own hidden tests: {detail}"
