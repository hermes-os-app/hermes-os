"""REASONING battery: structural shape, plus rigorous self-consistency.

Every numeric/science answer is recomputed here from the same arithmetic
the prompt describes (never re-typed by hand a second time — computed).
Every logic-grid puzzle is solved by real brute-force constraint search
over itertools.permutations, not by re-deriving it by hand a second time
either — a hand-rederivation would just repeat whatever mistake produced
the wrong "expected" value in the first place. Several tasks in this
battery were found wrong exactly this way during authoring: the original
S1-S4 pass, the round-1 S5-S8 hardening pass (after the first Full
calibration found every task saturated at 1.0 — several clue sets had
zero or non-unique solutions), and this round-2 pass (after round 1's
harder content STILL scored a live, correctly-routed 32/32 for both
gpt-oss-20b-128k and qwen3.8-27b-iq3s-64k — VRAM-confirmed real models, not the
stale-process bug the first calibration run turned out to have). Round 2
adds larger grids, exact large-number arithmetic, and multi-part answers
requiring every sub-part correct at once; brute-force re-verification
here caught a non-unique s5-t2 clue set, an over-constrained s6-t2 clue,
a floating-point-imprecise s6-t4 crossing time (fixed with exact
fractions), an under-constrained s8-t3 color grid, and backwards
applicant numbers in s8-t2 that would have made the Simpson's-paradox
setup contradict its own premise — none found by re-reading the prose.
"""
from __future__ import annotations

from itertools import permutations

from backend.benchmark_suite import registry, validators
from backend.benchmark_suite.schema import Role


def _by_id(task_id: str):
    tasks = {t.id: t for t in registry.load_role(Role.REASONING)}
    return tasks[task_id]


def _score(task_id: str, output: str) -> float:
    task = _by_id(task_id)
    score, _ = validators.validate(task.validator, output, task.validator_args, {})
    return score


def test_structural_shape_matches_the_mission_contract():
    tasks = registry.load_role(Role.REASONING)
    assert len(tasks) == 32
    assert sum(1 for t in tasks if t.quick) == 8
    assert sorted({t.step for t in tasks}) == list(range(1, 9))


# ── mathematics / science: answers recomputed here, not re-typed ──────

def test_s1_t1_arithmetic():
    assert _score("reas-s1-t1", f"Answer: {13 * 12}") == 1.0


def test_s1_t4_speed():
    assert _score("reas-s1-t4", f"Answer: {100 / 5}") == 1.0


def test_s2_t1_two_step():
    assert _score("reas-s2-t1", f"Answer: {50 - 18 + 5}") == 1.0


def test_s2_t4_density():
    assert _score("reas-s2-t4", f"Answer: {5000 / 2}") == 1.0


def test_s3_t1_percentage_then_subtract():
    remaining = 80 - 0.15 * 80 - 3
    assert _score("reas-s3-t1", f"Answer: {remaining}") == 1.0


def test_s3_t4_celsius_to_kelvin():
    assert _score("reas-s3-t4", f"Answer: {37 + 273.15}") == 1.0


def test_s4_t1_combined_pipe_rate():
    hours = 1 / (1 / 10 + 1 / 15)
    assert _score("reas-s4-t1", f"Answer: {hours}") == 1.0


def test_s4_t3_resource_allocation_double_cap():
    by_job_cap = 10 - 6
    by_core_cap = (20 - 6 * 2) // 2
    assert min(by_job_cap, by_core_cap) == 4
    assert _score("reas-s4-t3", "Answer: 4") == 1.0


def test_s4_t4_chained_unit_conversion():
    kmh = (1000 / 50) * 3.6
    assert _score("reas-s4-t4", f"Answer: {kmh}") == 1.0


def test_s5_t1_large_number_warehouse_chain():
    """Three-category warehouse chain, Phase 2 revision: A gains then
    loses 15% of its new total; B loses 22% then gains a flat amount; C
    is capped at 900 and the cap must actually trigger. Recomputed
    independently against the real prompt text (Category A: 1200+340,
    then -15% of the new total; Category B: 950-22%, then +210; Category
    C: 680+280 clipped to a 900 cap)."""
    cat_a = round((1200 + 340) * 0.85)  # gain then lose 15% of the new total
    cat_b = (950 - round(950 * 0.22)) + 210  # lose 22%, then gain a flat amount
    cat_c_raw = 680 + 280
    cat_c = min(cat_c_raw, 900)
    cap_triggered = cat_c_raw > 900
    total = cat_a + cat_b + cat_c
    assert (total, cap_triggered) == (3160, True)
    assert _score("reas-s5-t1", f"Answer: {total}, {'yes' if cap_triggered else 'no'}") == 1.0
    assert _score("reas-s5-t1", f"Answer: {total}, {'no' if cap_triggered else 'yes'}") == 0.0


def test_s5_t4_average_velocity_distance_in_km_with_caveat():
    avg_velocity = (3 + 19) / 2
    distance_m = avg_velocity * 5
    distance_km = distance_m / 1000
    assert abs(distance_km - 0.055) < 1e-9
    assert _score("reas-s5-t4", f"Answer: {distance_km}") == 1.0


def test_s6_t1_large_number_four_stage_compounding():
    final_value = 84000 * 1.18 * 0.92 * 1.07 * 0.95
    assert abs(final_value - 92695.04) < 0.01
    assert _score("reas-s6-t1", f"Answer: {round(final_value, 2)}") == 1.0


def test_s6_t4_two_leg_pursuit_domain_check():
    from fractions import Fraction as F

    vA, delay = F(4), F(3)
    vB1, vB1_dur, vB2 = F(6), F(2), F(14)
    # leg-1 candidate must be OUT of domain - the task is only meaningful
    # (and only "hard" rather than "misleading") if a solver naively
    # stopping at the first equation gets this wrong.
    t1 = vB1 * delay / (vB1 - vA)
    assert (t1 - delay) > vB1_dur
    t_end1 = delay + vB1_dur
    posB_end1 = vB1 * vB1_dur
    t2 = (vB2 * t_end1 - posB_end1) / (vB2 - vA)
    assert (t2 - delay) > vB1_dur  # genuinely falls in leg 2
    assert vA * t2 == posB_end1 + vB2 * (t2 - t_end1)
    assert float(t2) == 5.8
    assert _score("reas-s6-t4", f"Answer: {float(t2)}") == 1.0
    # the naive leg-1-only answer (t=9) must NOT score.
    assert _score("reas-s6-t4", "Answer: 9") == 0.0


def test_s7_t1_six_contractor_chain_highest_and_second_lowest():
    x = 15000
    w = x + 3200
    y = w * 0.82
    z = (x + y) / 2
    u = w - y
    v = (u + z) / 2 + 500
    bids = {"Contractor W": w, "Contractor X": x, "Contractor Y": y,
            "Contractor Z": z, "Contractor U": u, "Contractor V": v}
    ordered = sorted(bids.items(), key=lambda kv: kv[1])
    highest_name = ordered[-1][0]
    second_lowest = round(ordered[1][1])
    assert highest_name == "Contractor W"
    assert second_lowest == 9619
    assert _score("reas-s7-t1", f"Answer: {highest_name}, {second_lowest}") == 1.0


def test_s7_t2_two_sequential_bayesian_updates():
    prevalence, sens, spec = 0.03, 0.88, 0.93
    p_pos1 = prevalence * sens + (1 - prevalence) * (1 - spec)
    post1 = prevalence * sens / p_pos1
    p_pos2 = post1 * sens + (1 - post1) * (1 - spec)
    post2 = post1 * sens / p_pos2
    post2_pct = round(post2 * 100, 1)
    assert abs(post2_pct - 83.0) < 0.1
    # answering only the first update (~28%) must NOT score - that is
    # exactly the trap this task adds over round 1's single-update version.
    assert _score("reas-s7-t2", f"Answer: {round(post1 * 100, 1)}") == 0.0
    assert _score("reas-s7-t2", f"Answer: {post2_pct}") == 1.0


def test_s7_t4_pump_energy_with_friction_loss_to_cart_velocity_kmh():
    import math

    pe_joules = 65 * 9.8 * 11
    pe_after_loss = pe_joules * 0.88
    velocity_ms = math.sqrt(pe_after_loss / (0.5 * 3))
    velocity_kmh = round(velocity_ms * 3.6, 1)
    assert abs(velocity_kmh - 230.8) < 0.05
    # ignoring the friction loss (naive 100%-transfer answer) must differ
    # enough from the real answer that the trap actually bites.
    naive_ms = math.sqrt(pe_joules / (0.5 * 3))
    naive_kmh = round(naive_ms * 3.6, 1)
    assert abs(naive_kmh - velocity_kmh) > 2.0
    assert _score("reas-s7-t4", f"Answer: {velocity_kmh}") == 1.0


def test_s8_t1_six_vendor_layered_disqualification_multi_part():
    # A: late, no extension -> DQ. C: no certification -> DQ.
    # F: missing insurance doc -> DQ.
    effective_bids = {
        "Vendor B": 10500,
        "Vendor D": round(9200 * 1.12),
        "Vendor E": 10100,
    }
    lowest_vendor = min(effective_bids, key=effective_bids.get)
    assert lowest_vendor == "Vendor E"
    assert effective_bids[lowest_vendor] == 10100
    assert _score("reas-s8-t1", f"Answer: {lowest_vendor}, {effective_bids[lowest_vendor]}") == 1.0


def test_s8_t4_filter_six_trucks_then_balance_split():
    trucks = {
        "Truck2": {"cap": 700, "load": 380},
        "Truck3": {"cap": 650, "load": 210},
        "Truck5": {"cap": 500, "load": 300},
    }
    # Truck1 (0 spare), Truck4 (maintenance), Truck6 (50 spare) all excluded.
    assert 900 - 900 < 100
    assert 800 - 750 < 100
    shipment = 340
    best_overall = None
    for a, b in ((k1, k2) for i, k1 in enumerate(trucks) for k2 in list(trucks)[i + 1:]):
        cap_a, load_a = trucks[a]["cap"], trucks[a]["load"]
        cap_b, load_b = trucks[b]["cap"], trucks[b]["load"]
        best_pair = None
        for xa in range(0, shipment + 1):
            xb = shipment - xa
            fa, fb = load_a + xa, load_b + xb
            if fa > cap_a or fb > cap_b:
                continue
            spread = abs(fa - fb)
            if best_pair is None or spread < best_pair[0]:
                best_pair = (spread, fa, fb)
        if best_pair is None:
            continue
        if best_overall is None or best_pair[0] < best_overall[0]:
            best_overall = (best_pair[0], a, b, best_pair[1], best_pair[2])
    spread, ta, tb, fa, fb = best_overall
    assert (ta, tb) == ("Truck2", "Truck3")
    assert spread == 0
    assert fa == fb == 465
    assert _score("reas-s8-t4", f"Answer: {ta}, {tb}, {min(fa, fb)}") == 1.0


# ── logic grids: solved by real brute-force search, not by hand ──────

def test_s3_t2_pet_ownership():
    people = ["Mira", "Tobin", "Ines"]
    pets = ["cat", "dog", "bird"]
    solutions = []
    for assignment in permutations(pets):
        owner = dict(zip(people, assignment))
        if owner["Tobin"] in ("cat", "dog"):
            continue
        if owner["Ines"] != "dog":
            continue
        solutions.append(owner)
    assert len(solutions) == 1
    cat_owner = next(p for p, pet in solutions[0].items() if pet == "cat")
    assert cat_owner == "Mira"
    assert _score("reas-s3-t2", f"Answer: {cat_owner}") == 1.0


def test_s4_t2_truth_teller_and_liar():
    solutions = []
    for kade_truth, rin_truth in ((True, False), (False, True)):
        kade_statement_true = not rin_truth  # "Rin always lies"
        if kade_statement_true != kade_truth:
            continue
        rin_statement_true = (kade_truth != rin_truth)  # "exactly one tells truth"
        if rin_statement_true != rin_truth:
            continue
        solutions.append((kade_truth, rin_truth))
    assert len(solutions) == 1
    kade_truth, rin_truth = solutions[0]
    truth_teller = "Kade" if kade_truth else "Rin"
    assert truth_teller == "Rin"
    assert _score("reas-s4-t2", f"Answer: {truth_teller}") == 1.0


def test_s5_t2_six_engineers_alphabetical_ordering_and_tiebreak_clues():
    people = ["Farah", "Garrett", "Hana", "Ilya", "Jonas", "Keiko"]
    projects = ["Atlas", "Borealis", "Cascade", "Delta", "Ember", "Falcon"]
    solutions = []
    for assignment in permutations(projects):
        lead = dict(zip(people, assignment))
        if lead["Farah"] in ("Atlas", "Cascade"):
            continue
        if lead["Garrett"] in ("Cascade", "Atlas"):
            continue
        garrett_idx = projects.index(lead["Garrett"])
        hana_idx = projects.index(lead["Hana"])
        if hana_idx != garrett_idx + 1:
            continue
        if lead["Ilya"] == "Delta":
            continue
        if lead["Jonas"] not in ("Ember", "Falcon"):
            continue
        remaining_ef = [p for p in ("Ember", "Falcon") if p != lead["Jonas"]]
        if lead["Keiko"] != remaining_ef[0]:
            continue
        if lead["Jonas"] >= lead["Keiko"]:
            continue
        solutions.append(lead)
    assert len(solutions) == 1, f"expected a unique solution, found {len(solutions)}"
    cascade_lead = next(p for p, proj in solutions[0].items() if proj == "Cascade")
    assert cascade_lead == "Hana"
    assert _score("reas-s5-t2", f"Answer: {cascade_lead}") == 1.0


def test_s6_t2_six_person_seating_relative_parity_and_adjacency_clues():
    people = ["Ravi", "Sana", "Tomas", "Uma", "Vik", "Wren"]
    seats = [1, 2, 3, 4, 5, 6]
    solutions = []
    for assignment in permutations(seats):
        pos = dict(zip(people, assignment))
        if abs(pos["Sana"] - pos["Vik"]) != 3:  # exactly two people between them
            continue
        if pos["Ravi"] != pos["Uma"] + 1:
            continue
        if pos["Vik"] != pos["Uma"] - 1:
            continue
        if pos["Vik"] % 2 == 0:
            continue
        if not (pos["Uma"] < pos["Tomas"]):
            continue
        if pos["Wren"] != pos["Tomas"] + 1:
            continue
        solutions.append(pos)
    assert len(solutions) == 1, f"expected a unique solution, found {len(solutions)}"
    seat3 = next(p for p, s in solutions[0].items() if s == 3)
    assert seat3 == "Ravi"
    assert _score("reas-s6-t2", f"Answer: {seat3}") == 1.0


def test_s7_t3_six_analyst_market_and_city_grid():
    people = ["Noor", "Omar", "Petra", "Quinn", "Rosa", "Sam"]
    markets = ["Bonds", "Commodities", "Currencies", "Equities", "Derivatives", "RealEstate"]
    cities = ["Austin", "Boston", "Chicago", "Denver", "Erie", "Fargo"]
    solutions = []
    for market_assignment in permutations(markets):
        market_of = dict(zip(people, market_assignment))
        if market_of["Omar"] != "Currencies":
            continue
        if market_of["Rosa"] != "Derivatives":
            continue
        if market_of["Petra"] in ("Equities", "Bonds"):
            continue
        if market_of["Sam"] != "RealEstate":
            continue
        for city_assignment in permutations(cities):
            city_of = dict(zip(people, city_assignment))
            if city_of["Noor"] in ("Austin", "Boston"):
                continue
            if city_of["Omar"] != "Denver":
                continue
            if city_of["Quinn"] == "Chicago":
                continue
            if city_of["Sam"] != "Fargo":
                continue
            equities_person = next(p for p, m in market_of.items() if m == "Equities")
            if city_of[equities_person] != "Chicago":
                continue
            bonds_person = next(p for p, m in market_of.items() if m == "Bonds")
            if city_of[bonds_person] != "Erie":
                continue
            commodities_person = next(p for p, m in market_of.items() if m == "Commodities")
            if city_of[commodities_person] != "Boston":
                continue
            solutions.append((market_of, city_of))
    assert len(solutions) == 1, f"expected a unique solution, found {len(solutions)}"
    bonds_person = next(p for p, m in solutions[0][0].items() if m == "Bonds")
    assert bonds_person == "Quinn"
    assert _score("reas-s7-t3", f"Answer: {bonds_person}") == 1.0


def test_s8_t3_six_house_four_attribute_grid():
    people = ["Arun", "Bella", "Caleb", "Dana", "Ezra", "Finn"]
    houses = [1, 2, 3, 4, 5, 6]
    pets = ["Cat", "Dog", "Fish", "Bird", "Turtle", "Hamster"]
    drinks = ["Tea", "Coffee", "Juice", "Water", "Soda", "Cocoa"]
    colors = ["Red", "Blue", "Green", "Yellow", "White", "Gray"]
    solutions = []
    for house_assignment in permutations(houses):
        house_of = dict(zip(people, house_assignment))
        if house_of["Arun"] != 1:
            continue
        if house_of["Ezra"] != house_of["Caleb"] - 1:
            continue
        if house_of["Finn"] != 6:
            continue
        for pet_assignment in permutations(pets):
            pet_of = dict(zip(people, pet_assignment))
            if pet_of["Dana"] != "Bird":
                continue
            turtle_person = next(p for p, pet in pet_of.items() if pet == "Turtle")
            if house_of["Bella"] != house_of[turtle_person] + 1:
                continue
            dog_person = next(p for p, pet in pet_of.items() if pet == "Dog")
            if house_of[dog_person] != 5:
                continue
            cat_person = next(p for p, pet in pet_of.items() if pet == "Cat")
            if house_of[cat_person] == 1:
                continue
            if pet_of["Finn"] != "Hamster":
                continue
            for drink_assignment in permutations(drinks):
                drink_of = dict(zip(people, drink_assignment))
                if drink_of["Caleb"] != "Coffee":
                    continue
                fish_person = next(p for p, pet in pet_of.items() if pet == "Fish")
                if drink_of[fish_person] != "Juice":
                    continue
                house3_person = next(p for p, h in house_of.items() if h == 3)
                if drink_of[house3_person] != "Water":
                    continue
                tea_person = next(p for p, d in drink_of.items() if d == "Tea")
                if house_of[tea_person] != house_of["Dana"] + 1:
                    continue
                if drink_of["Finn"] != "Cocoa":
                    continue
                for color_assignment in permutations(colors):
                    color_of = dict(zip(people, color_assignment))
                    if color_of["Arun"] != "Red":
                        continue
                    if color_of[fish_person] != "Green":
                        continue
                    house6_person = next(p for p, h in house_of.items() if h == 6)
                    if color_of[house6_person] != "Gray":
                        continue
                    if color_of["Ezra"] >= color_of["Dana"]:
                        continue
                    if color_of["Caleb"] == "Blue":
                        continue
                    if color_of["Dana"] == "Yellow":
                        continue
                    solutions.append((house_of, pet_of, drink_of, color_of))
    assert len(solutions) == 1, f"expected a unique solution, found {len(solutions)}"
    fish_owner = next(p for p, pet in solutions[0][1].items() if pet == "Fish")
    assert fish_owner == "Bella"
    assert _score("reas-s8-t3", f"Answer: {fish_owner}") == 1.0


# ── the remaining simple logic/constraint checks ──────────────────────

def test_s1_t2_simple_syllogism():
    assert _score("reas-s1-t2", "Answer: yes") == 1.0


def test_s1_t3_capacity_fits():
    assert _score("reas-s1-t3", "Answer: yes") == 1.0


def test_s2_t2_contrapositive():
    assert _score("reas-s2-t2", "Answer: no") == 1.0


def test_s2_t3_conjunction_fails():
    assert _score("reas-s2-t3", "Answer: no") == 1.0


def test_s3_t3_scheduling_by_elimination():
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    excluded = {"Monday", "Tuesday", "Thursday", "Friday"}
    remaining = [d for d in days if d not in excluded]
    assert remaining == ["Wednesday"]
    assert _score("reas-s3-t3", f"Answer: {remaining[0]}") == 1.0


def test_s5_t3_ordered_shipping_rules_first_match_wins_multi_part():
    """Phase 2 revision: a $250 order with unknown Prime status. Rule 1
    (>$500) never matches. If Prime: Rule 2 (>$200 AND Prime) matches ->
    free. If not Prime: Rule 2 fails, Rule 3 (>$100) matches -> $5 fee,
    not free. The two branches disagree on whether shipping is free, so
    the only correct answer is "cannot be determined"."""
    order_total = 250

    def outcome(is_prime: bool) -> tuple[bool, float]:
        if order_total > 500:
            return True, 0.0
        if order_total > 200 and is_prime:
            return True, 0.0
        if order_total > 100:
            return False, 5.0
        return False, 12.0

    prime_outcome = outcome(True)
    not_prime_outcome = outcome(False)
    assert prime_outcome == (True, 0.0)
    assert not_prime_outcome == (False, 5.0)
    assert prime_outcome[0] != not_prime_outcome[0]  # genuinely underdetermined
    assert _score("reas-s5-t3", "Answer: cannot be determined") == 1.0
    assert _score("reas-s5-t3", "Answer: no, 5") == 0.0


def test_s6_t3_four_meeting_two_linked_grids_multi_part():
    rooms = ["Alpha", "Beta", "Gamma", "Delta"]
    times = ["9am", "11am", "1pm", "3pm"]
    meetings = ["BudgetReview", "DesignSync", "HiringPanel", "VendorCall"]
    solutions = []
    for room_assignment in permutations(rooms):
        room_of = dict(zip(meetings, room_assignment))
        if room_of["BudgetReview"] == "Alpha":
            continue
        for time_assignment in permutations(times):
            time_of = dict(zip(meetings, time_assignment))
            if time_of["DesignSync"] != "11am":
                continue
            if time_of["HiringPanel"] == "9am":
                continue
            gamma_meeting = next(m for m, r in room_of.items() if r == "Gamma")
            if time_of[gamma_meeting] != "3pm":
                continue
            beta_meeting = next(m for m, r in room_of.items() if r == "Beta")
            if time_of[beta_meeting] == "11am":
                continue
            if time_of["VendorCall"] == "1pm":
                continue
            if room_of["VendorCall"] == "Delta":
                continue
            delta_meeting = next(m for m, r in room_of.items() if r == "Delta")
            if time_of[delta_meeting] != "9am":
                continue
            solutions.append((room_of, time_of))
    assert len(solutions) == 1, f"expected a unique solution, found {len(solutions)}"
    room_of, time_of = solutions[0]
    assert (room_of["BudgetReview"], time_of["BudgetReview"]) == ("Delta", "9am")
    assert _score("reas-s6-t3", f"Answer: {room_of['BudgetReview']}, {time_of['BudgetReview']}") == 1.0


def test_s8_t2_simpsons_paradox_with_raw_count_gap():
    # Women have the higher admit RATE in EVERY department (35% > 30% in
    # Engineering, 92% > 90% in Arts). For the classic paradox, men must
    # concentrate applications in the HIGH-admit department (Arts) and
    # women in the LOW-admit one (Engineering) - round 1's numbers had
    # this backwards, which would have made women's overall rate higher
    # and contradicted the task's own premise; this recomputes it for real.
    eng_men_apply, eng_women_apply = 100, 400
    eng_men_rate, eng_women_rate = 0.30, 0.35
    arts_men_apply, arts_women_apply = 400, 100
    arts_men_rate, arts_women_rate = 0.90, 0.92
    assert eng_women_rate > eng_men_rate
    assert arts_women_rate > arts_men_rate

    eng_men_admit = round(eng_men_apply * eng_men_rate)
    eng_women_admit = round(eng_women_apply * eng_women_rate)
    arts_men_admit = round(arts_men_apply * arts_men_rate)
    arts_women_admit = round(arts_women_apply * arts_women_rate)

    overall_men_rate = (eng_men_admit + arts_men_admit) / (eng_men_apply + arts_men_apply)
    overall_women_rate = (eng_women_admit + arts_women_admit) / (eng_women_apply + arts_women_apply)
    # the paradox: men's overall rate is higher despite losing every dept.
    assert overall_men_rate > overall_women_rate

    gap_eng = abs(eng_women_admit - eng_men_admit)
    gap_arts = abs(arts_women_admit - arts_men_admit)
    larger_gap_dept = "Arts" if gap_arts > gap_eng else "Engineering"
    assert larger_gap_dept == "Arts"
    assert _score("reas-s8-t2", f"Answer: no, {larger_gap_dept}") == 1.0
    # comparing raw rates instead of raw counts is the trap this adds over
    # round 1 - it must not accidentally also produce "Arts" as a fluke.
    assert _score("reas-s8-t2", "Answer: no, Engineering") == 0.0
