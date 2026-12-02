"""Incremental scanner with mandatory, explicitly supplied session calendars."""
from argus.domain import DataProvenance, OHLCVCandle
from argus.historical import instant, validate_candle
from argus.technical import TechnicalContext
from argus.temporal import expected_intervals


class TechnicalScanner:
    def __init__(self, store=None, *, sessions, gap_recovery=None, rvol_lookback=20, rvol_threshold=1.5):
        if not sessions:
            raise ValueError('a versioned session calendar is required')
        self.sessions = list(sessions)
        self.gap_recovery = gap_recovery
        self.rvol_lookback, self.rvol_threshold = rvol_lookback, rvol_threshold
        self._interval_cache = {}
        self._calendar_versions = {}
        self._specialized = any(s.instrument_id is not None for s in self.sessions)
        self._last_index = {}
        self.contexts = {}
        self.snapshots = {}
        self.quality_issues = []
        self.store = store

    def _calendar(self, instrument_id, timeframe):
        # Generic calendars can safely share one index across all instruments.
        cache_key = (instrument_id if self._specialized else None, timeframe)
        if cache_key not in self._interval_cache:
            intervals = expected_intervals(self.sessions, timeframe, instrument_id)
            if not intervals:
                raise ValueError('no eligible intervals for this instrument')
            self._interval_cache[cache_key] = {
                (x['session_id'], x['start'], x['end']): index
                for index, x in enumerate(intervals)
            }
            versions = {s.calendar_version for s in self.sessions if s.instrument_id in (None, instrument_id)}
            self._calendar_versions[cache_key] = next(iter(versions))
        return self._interval_cache[cache_key]

    def update(self, candle, *, stale=False):
        # Reject unvalidated source data even if a caller asserts continuity.
        validate_candle(candle)
        provenance = DataProvenance.model_validate(candle['provenance'])
        if provenance.source != candle['source'] or provenance.data_mode.value != candle['data_mode']:
            raise ValueError('candle provenance does not match its source or data mode')
        OHLCVCandle.model_validate({
            k: candle[k] for k in ('instrument_id','timeframe','session_id','start','end',
                                    'available_at','open','high','low','close','volume',
                                    'adjustment_basis','provenance','finalized','revision')
        })
        sampled = candle.get('construction') == 'SAMPLED_PRICE' or candle.get('ohlc_quality') == 'OBSERVED_UPDATES_NOT_EXCHANGE_OHLC'
        # Quote samples cannot certify exchange OHLC or confirmed opportunities.
        stale = stale or sampled
        key = (candle['instrument_id'],candle['timeframe'])
        interval = (candle['session_id'], instant(candle['start']), instant(candle['end']))
        index = self._calendar(*key).get(interval)
        if index is None:
            raise ValueError('candle does not match an eligible calendar interval')
        if key not in self.contexts:
            self.contexts[key] = TechnicalContext(*key, lookback=self.rvol_lookback, threshold=self.rvol_threshold)
        context = self.contexts[key]
        previous = self._last_index.get(key)
        if candle['finalized'] and previous is not None and index < previous:
            raise ValueError('out-of-order candle requires reconstruction')
        # Same-interval updates must still be checked by TechnicalContext:
        # duplicates are idempotent; revisions must go through reconstruction.
        contiguous = previous is None or index <= previous + 1
        issue = None
        if candle['finalized'] and not contiguous:
            version_key = (key[0] if self._specialized else None, key[1])
            issue = {'kind':'MISSING_ELIGIBLE_INTERVALS','instrument_id':key[0],
                     'timeframe':key[1], 'missing_count':index-previous-1,
                     'after':context.last_record['end'], 'before':candle['start'],
                     'calendar_version':self._calendar_versions[version_key]}
            if self.gap_recovery is not None:
                try:
                    self.gap_recovery(dict(issue))
                except Exception:
                    context.invalidate()
                    self.quality_issues.append(issue)
                    prior = self.snapshots.get(key)
                    if prior is not None:
                        self.snapshots[key] = {**prior, 'status':'STALE', 'events':[], 'opportunity':False,
                                               'explanation':'Gap recovery failed; reconstruction required.'}
                    raise
        output = context.update(candle,contiguous=contiguous,stale=stale)
        if output['status'] == 'DUPLICATE' and stale:
            context.invalidate()
            previous_snapshot = self.snapshots.get(key)
            if previous_snapshot is not None:
                previous_snapshot = dict(previous_snapshot)
                previous_snapshot.update(status='STALE',events=[],opportunity=False,
                                         explanation='Data is stale; confirmed events are suppressed.')
                self.snapshots[key] = previous_snapshot
            return {'status':'STALE','events':[],'opportunity':False}
        if output['status'] in ('VALID','STALE'):
            if sampled:
                output['data_quality'] = 'OBSERVED_UPDATES_NOT_EXCHANGE_OHLC'
            if stale:
                output['events'] = []
                output['opportunity'] = False
                output['explanation'] = 'Data is stale; confirmed events are suppressed.'
                # Never resume confirmed calculations using a stale interval.
                # Fresh updates must rebuild the rolling warm-up or replay
                # from authoritative recovered candles.
                context.invalidate()
            self._last_index[key] = index
            if issue is not None:
                self.quality_issues.append(issue)
                output['data_quality_issue'] = issue
            output['calendar_version'] = self._calendar_versions[(key[0] if self._specialized else None, key[1])]
            self.snapshots[key]=output
            if self.store:
                try:
                    with self.store.transaction():
                        for event in output['events']:
                            self.store.put_record('technical_event',event['event_id'],event)
                except Exception:
                    # A failed durable write must not leave an apparently
                    # usable rolling state or published snapshot in memory.
                    context.invalidate()
                    self.snapshots.pop(key, None)
                    raise
        return output

    def query(self, *, timeframe=None, instrument=None, trend=None, confirmation=None, limit=100, offset=0):
        if limit < 1 or limit > 1000 or offset < 0: raise ValueError('invalid pagination')
        rows=[v for (i,t),v in sorted(self.snapshots.items())
              if (not timeframe or t==timeframe) and (not instrument or i==instrument)
              and (not trend or v['trend']['5/20']==trend) and (not confirmation or v['volume_confirmation']==confirmation)]
        return {'total':len(rows),'rows':rows[offset:offset+limit],'data_mode':'MIXED_OR_SYNTHETIC',
                'limitations':['calendar source and horizon require independent verification','corrections require reconstruction']}
