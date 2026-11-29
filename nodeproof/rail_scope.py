"""Synthetic two-rail startup rig and normal proof-system ingestion.

A bench tick carries two biased raw samples (one per rail).  The bypass
reference meter only reports the true per-tick total, so a correction is a
pair of integer zero offsets that the two rails share at every tick.  A
zero ticket additionally constrains each offset to a per-tick integer
range, limits adjacent-tick drift to one on both rails, fixes the first and
last A offsets and fixes the whole-strip sum of the A offsets.

The solver below never enumerates whole-strip corrections (their number can
grow exponentially).  It keeps finite reachability state keyed by the
current A offset and the A-offset prefix sum, which is enough to decide
joint attainability of any per-tick or per-window quantity and to rebuild a
single complete, replayable correction as witness.
"""
from dataclasses import dataclass
from hashlib import sha256

from .store import rows, run


RAW_A = (8, 9, 8, 7)
RAW_B = (7, 8, 7, 6)
REFERENCE = (12, 14, 12, 11)


def read_scope(raw_a, raw_b, zero_a, zero_b):
    return (tuple(raw - zero for raw, zero in zip(raw_a, zero_a, strict=True)),
            tuple(raw - zero for raw, zero in zip(raw_b, zero_b, strict=True)))


def envelope(waves):
    return bytes((max(max(a) for a, _ in waves), max(a[1] + a[2] for a, _ in waves)))


def trace(wave):
    a, b = wave
    return bytes(value for pair in zip(a, b, strict=True) for value in pair)


@dataclass(frozen=True)
class ZeroTicket:
    """Whole-strip zero offset ticket shared by both rails at every tick."""

    range_a: tuple          # per-tick inclusive integer ranges for the A zero
    range_b: tuple          # per-tick inclusive integer ranges for the B zero
    first_a: int
    last_a: int
    total_a: int
    max_drift: int = 1

    def __post_init__(self):
        if not (len(self.range_a) == len(self.range_b)):
            raise ValueError('ticket range length mismatch')


@dataclass(frozen=True)
class Correction:
    """One complete, legal whole-strip correction and the waves it yields."""

    zero_a: tuple
    zero_b: tuple
    wave_a: tuple
    wave_b: tuple


class InfeasibleCorrection(Exception):
    """Raised when no complete correction satisfies the raw readings and ticket."""


class CorrectionSolver:
    """Solve joint zero-offset constraints from raw readings and a zero ticket.

    State while scanning ticks is ``(a_zero, a_prefix_sum)``.  A state is
    reachable only when a whole strip can still be completed through it, so
    every retained local extreme is jointly attainable with a replayable
    witness rather than picked independently per tick.
    """

    def __init__(self, raw_a, raw_b, reference, ticket):
        n = len(raw_a)
        if not (len(raw_b) == n and len(reference) == n and len(ticket.range_a) == n):
            raise ValueError('raw reading and ticket lengths disagree')
        self.raw_a = tuple(raw_a)
        self.raw_b = tuple(raw_b)
        self.reference = tuple(reference)
        self.ticket = ticket
        self.n = n
        # B zero is forced by the bypass per-tick true total:
        #   raw_a + raw_b - za - zb = reference  =>  zb = s - za
        self._s = tuple(raw_a[t] + raw_b[t] - reference[t] for t in range(n))
        self._candidates = tuple(
            sorted(z for z in range(ticket.range_a[t][0], ticket.range_a[t][1] + 1)
                   if self._legal_pair(t, z))
            for t in range(n))
        self._forward = None
        self._backward = None
        self._through_table = None

    def _legal_pair(self, t, z):
        """A offset z at tick t must leave both offsets inside ticket ranges."""
        zb = self._s[t] - z
        if not (self.ticket.range_b[t][0] <= zb <= self.ticket.range_b[t][1]):
            return False
        if t == 0 and z != self.ticket.first_a:
            return False
        if t == self.n - 1 and z != self.ticket.last_a:
            return False
        return True

    def _transition(self, t, z, prev):
        """Adjacent-tick drift bound on both rails (t > 0)."""
        if abs(z - prev) > self.ticket.max_drift:
            return False
        if abs((self._s[t] - z) - (self._s[t - 1] - prev)) > self.ticket.max_drift:
            return False
        return True

    def build_forward(self):
        """reachable[t] maps (a_zero, prefix_sum) to the predecessor a_zero."""
        if self._forward is not None:
            return self._forward
        reachable = []
        first = {}
        for z in self._candidates[0]:
            first[(z, z)] = None
        reachable.append(first)
        for t in range(1, self.n):
            layer = {}
            previous = reachable[t - 1]
            for z in self._candidates[t]:
                for (pz, psum), _ in previous.items():
                    if self._transition(t, z, pz):
                        key = (z, psum + z)
                        if key not in layer:
                            layer[key] = pz
            reachable.append(layer)
        self._forward = reachable
        return reachable

    def build_backward(self):
        """can[t] maps (a_zero, suffix_sum_from_t) to a successor a_zero."""
        if self._backward is not None:
            return self._backward
        can = [None] * self.n
        last = {}
        for z in self._candidates[self.n - 1]:
            last[(z, z)] = None
        can[self.n - 1] = last
        for t in range(self.n - 2, -1, -1):
            layer = {}
            following = can[t + 1]
            for z in self._candidates[t]:
                for (nz, nsum), _ in following.items():
                    if self._transition(t + 1, nz, z):
                        key = (z, z + nsum)
                        if key not in layer:
                            layer[key] = nz
            can[t] = layer
        self._backward = can
        return can

    def feasible(self):
        if not self._candidates[0]:
            return False
        return any(prefix == self.ticket.total_a
                   for _, prefix in self.build_forward()[self.n - 1])

    def _through(self, t, z):
        """Prefix sums p for which (z,p) at tick t lies on some full strip."""
        return self.through_table()[t].get(z, ())

    def through_table(self):
        """through[t] maps each viable A offset to its full-strip prefix sums.

        Built once: a value is jointly attainable only when a forward prefix
        and a backward suffix meet at the ticket's whole-strip total.
        """
        if self._through_table is not None:
            return self._through_table
        forward = self.build_forward()
        backward = self.build_backward()
        table = []
        for t in range(self.n):
            pre = {}
            for (zz, p) in forward[t]:
                pre.setdefault(zz, []).append(p)
            post = {}
            for (zz, q) in backward[t]:
                post.setdefault(zz, set()).add(q)
            layer = {}
            for zz, prefixes in pre.items():
                targets = post.get(zz, ())
                viable = sorted({p for p in prefixes
                                 for q in targets
                                 if p + q - zz == self.ticket.total_a})
                if viable:
                    layer[zz] = tuple(viable)
            table.append(layer)
        self._through_table = table
        return table

    def witness(self, t=None, z=None):
        """Rebuild one complete legal correction, optionally through (t, z)."""
        forward = self.build_forward()
        backward = self.build_backward()
        if t is None:
            finals = sorted((zz, p) for (zz, p) in forward[self.n - 1]
                            if p == self.ticket.total_a)
            if not finals:
                raise InfeasibleCorrection('no complete correction satisfies the ticket')
            t = self.n - 1
            z, prefix = finals[0]
        else:
            through = sorted(self._through(t, z))
            if not through:
                raise InfeasibleCorrection(f'offset {z} at tick {t} is not jointly attainable')
            prefix = through[0]
        # Rebuild the prefix za[0..t] through (z, prefix) using parent links.
        chosen_a = [z]
        run_sum, run_z = prefix, z
        for k in range(t, 0, -1):
            prev = forward[k][(run_z, run_sum)]
            chosen_a.append(prev)
            run_sum -= run_z
            run_z = prev
        chosen_a.reverse()
        # Rebuild the suffix za[t+1..n-1]; backward[k] keys carry the sum
        # from tick k inclusive, so add the current offset back.
        tail = []
        run_z = z
        for k in range(t, self.n - 1):
            remaining = self.ticket.total_a - sum(chosen_a) - sum(tail) + run_z
            nxt = backward[k][(run_z, remaining)]
            tail.append(nxt)
            run_z = nxt
        return self._materialize(tuple(chosen_a + tail))

    def _materialize(self, zero_a):
        if len(zero_a) != self.n or sum(zero_a) != self.ticket.total_a:
            raise InfeasibleCorrection('rebuilt correction breaks the strip total')
        zero_b = tuple(self._s[t] - zero_a[t] for t in range(self.n))
        wave_a, wave_b = read_scope(self.raw_a, self.raw_b, zero_a, zero_b)
        correction = Correction(zero_a, zero_b, wave_a, wave_b)
        self.validate(correction)
        return correction

    def validate(self, correction):
        """Re-check every ticket and bypass constraint on a full correction."""
        za, zb = correction.zero_a, correction.zero_b
        if len(za) != self.n:
            raise InfeasibleCorrection('correction has the wrong length')
        for t in range(self.n):
            if not (self.ticket.range_a[t][0] <= za[t] <= self.ticket.range_a[t][1]):
                raise InfeasibleCorrection(f'A offset out of range at tick {t}')
            if not (self.ticket.range_b[t][0] <= zb[t] <= self.ticket.range_b[t][1]):
                raise InfeasibleCorrection(f'B offset out of range at tick {t}')
            if self.raw_a[t] - za[t] != correction.wave_a[t]:
                raise InfeasibleCorrection('A wave does not match raw minus zero')
            if self.raw_b[t] - zb[t] != correction.wave_b[t]:
                raise InfeasibleCorrection('B wave does not match raw minus zero')
            if correction.wave_a[t] + correction.wave_b[t] != self.reference[t]:
                raise InfeasibleCorrection(f'bypass total violated at tick {t}')
        if za[0] != self.ticket.first_a or za[-1] != self.ticket.last_a:
            raise InfeasibleCorrection('first/last A offset ticket violated')
        if sum(za) != self.ticket.total_a:
            raise InfeasibleCorrection('whole-strip A offset total violated')
        for t in range(1, self.n):
            if abs(za[t] - za[t - 1]) > self.ticket.max_drift:
                raise InfeasibleCorrection(f'A drift bound violated at tick {t}')
            if abs(zb[t] - zb[t - 1]) > self.ticket.max_drift:
                raise InfeasibleCorrection(f'B drift bound violated at tick {t}')

    def peak_bound(self):
        """Maximum single-tick A value over one complete legal correction."""
        forward = self.build_forward()
        if not any(p == self.ticket.total_a for _, p in forward[self.n - 1]):
            raise InfeasibleCorrection('no complete correction satisfies the ticket')
        best = None
        for t in range(self.n):
            for z in self._candidates[t]:
                if self._through(t, z):
                    value = self.raw_a[t] - z
                    if best is None or value > best.value:
                        best = Bound(value, self.witness(t, z))
        return best

    def window_bound(self, window):
        """Maximum sum of A values over a window, on one complete correction.

        A dedicated dynamic program tracks the window-internal offset sum in
        its own dimension; collapsing it into a scalar on the
        ``(offset, strip-total)`` state would merge paths that differ inside
        the window and lose the jointly attainable maximum.
        """
        window = tuple(sorted(window))
        if not window or min(window) < 0 or max(window) >= self.n \
                or len(set(window)) != len(window):
            raise ValueError('illegal contract window')
        in_window = frozenset(window)
        forward = self.build_forward()
        if not any(p == self.ticket.total_a for _, p in forward[self.n - 1]):
            raise InfeasibleCorrection('no complete correction satisfies the ticket')
        # layers[t] maps (z, strip_prefix_sum, window_prefix_sum) -> parent key.
        # index[t] groups those keys by their offset z for bounded transitions.
        first_layer = {(z, z, z if 0 in in_window else 0): None
                       for z in self._candidates[0]}
        layers = [first_layer]
        index = [{z: [key for key in first_layer if key[0] == z]
                  for z in self._candidates[0]}]
        for t in range(1, self.n):
            add = t in in_window
            nxt = {}
            nxt_index = {z: [] for z in self._candidates[t]}
            for z in self._candidates[t]:
                bucket = nxt_index[z]
                for pz in self._candidates[t - 1]:
                    if not self._transition(t, z, pz):
                        continue
                    for key in index[t - 1][pz]:
                        new_key = (z, key[1] + z, key[2] + (z if add else 0))
                        if new_key not in nxt:
                            nxt[new_key] = key
                            bucket.append(new_key)
            layers.append(nxt)
            index.append(nxt_index)
        finals = [key for key in layers[self.n - 1]
                  if key[1] == self.ticket.total_a]
        if not finals:
            raise InfeasibleCorrection('no complete correction satisfies the ticket')
        # A value sum over the window = sum(raw) - sum(zero) over it.
        run_key = min(finals, key=lambda key: key[2])
        zero_a = [run_key[0]]
        for t in range(self.n - 1, 0, -1):
            run_key = layers[t][run_key]
            zero_a.append(run_key[0])
        zero_a.reverse()
        witness = self._materialize(tuple(zero_a))
        value = sum(witness.wave_a[t] for t in window)
        return Bound(value, witness)

    def pointwise_maxima(self):
        """Naive per-tick A maxima; the middle pair need not co-occur on one strip."""
        if not self.feasible():
            raise InfeasibleCorrection('no complete correction satisfies the ticket')
        values = []
        for t in range(self.n):
            attainable = (self.raw_a[t] - z for z in self._candidates[t]
                          if self._through(t, z))
            values.append(max(attainable))
        return tuple(values)

    def minimum_peak_correction(self):
        """Lowest A peak, tie-broken by the lexicographically smallest interleaving."""
        forward = self.build_forward()
        if not any(p == self.ticket.total_a for _, p in forward[self.n - 1]):
            raise InfeasibleCorrection('no complete correction satisfies the ticket')
        lowest = self._minimum_peak(forward)
        restricted_backward = self._restricted_backward(lowest)

        def completable(t, z, new_prefix):
            # A suffix exists from (t, z) under the peak ceiling that lands on
            # the ticket's whole-strip total.
            return any(nz == z and new_prefix + suffix - z == self.ticket.total_a
                       for (nz, suffix) in restricted_backward[t])

        zero_a = []
        prefix = 0
        for t in range(self.n):
            options = []
            for z in self._candidates[t]:
                if self.raw_a[t] - z > lowest:
                    continue
                if t == 0:
                    if z != self.ticket.first_a:
                        continue
                elif not self._transition(t, z, zero_a[t - 1]):
                    continue
                if completable(t, z, prefix + z):
                    options.append(z)
            if not options:
                raise InfeasibleCorrection('minimum-peak reconstruction failed')
            # Smallest A wave value first, which at a fixed raw value means
            # the largest A zero; B then follows from the bypass total.  The
            # suffix check guarantees the greedy prefix never dead-ends.
            z = max(options)
            zero_a.append(z)
            prefix += z
        return self._materialize(tuple(zero_a))

    def _minimum_peak(self, forward):
        peak = {}
        for (z, prefix) in forward[0]:
            peak[(z, prefix)] = self.raw_a[0] - z
        for t in range(1, self.n):
            nxt = {}
            for z in self._candidates[t]:
                value_here = self.raw_a[t] - z
                for (pz, ps), best_so_far in peak.items():
                    if self._transition(t, z, pz):
                        key = (z, ps + z)
                        candidate = max(best_so_far, value_here)
                        if candidate < nxt.get(key, float('inf')):
                            nxt[key] = candidate
            peak = nxt
        return min(value for (z, p), value in peak.items()
                   if p == self.ticket.total_a)

    def _restricted_backward(self, ceiling):
        can = [None] * self.n
        can[self.n - 1] = {(z, z): None for z in self._candidates[self.n - 1]
                           if self.raw_a[self.n - 1] - z <= ceiling}
        for t in range(self.n - 2, -1, -1):
            layer = {}
            for z in self._candidates[t]:
                if self.raw_a[t] - z > ceiling:
                    continue
                for (nz, nsum) in can[t + 1]:
                    if self._transition(t + 1, nz, z):
                        key = (z, z + nsum)
                        if key not in layer:
                            layer[key] = nz
            can[t] = layer
        return can


@dataclass(frozen=True)
class Bound:
    """An attainable upper value plus the full correction that replays it."""

    value: int
    witness: Correction


def native_evidence(db, payload, approved, pool):
    def event(module, op, label, **fields):
        return run(db, module, {'op': op, 'id': label, 'event_id': label, **fields})

    assert event('instance', 'register', 'lab', node_uid='U', tenant='shop', cluster='offline',
                 generation=1)['decision'] == 'instance_active'
    assert event('instance', 'grant', 'shop-owner', instance='lab', tenant='shop', generation=1,
                 actor='synthetic-bench')['decision'] == 'owner_granted'
    event('attest', 'baseline', 'approved-read', pool=pool, generation=1,
          digest=sha256(approved).hexdigest())
    assert event('attest', 'challenge', 'ask', instance='lab', node_uid='U', boot_generation=1,
                 nonce='lab-only', issued=10, expires=20)['decision'] == 'challenge_issued'
    verdict = event('attest', 'measure', 'measured', challenge='ask', nonce='lab-only', pool=pool,
                    digest=sha256(payload).hexdigest(), at=15, attestation='proof', case='review')
    return {'wire': list(payload), 'verdict': verdict,
            'proof': rows(db, 'SELECT status,baseline FROM attestations'),
            'cases': rows(db, 'SELECT status,reason FROM quarantine_cases')}
