"""Hand-calculated numerical fixtures; continuity is checked separately."""
import importlib.util
from pathlib import Path

spec=importlib.util.spec_from_file_location('m0_technical',Path(__file__).resolve().parents[1]/'prototypes'/'technical.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_windows_warmup_constant_and_ramps():
    for n in (5,20,50,200):
        s=module.SMA(n)
        result=[s.push(float(x)) for x in range(1,n+2)]
        assert result[n-2] is None
        assert result[n-1]==(n+1)/2
        assert result[n]==(n+3)/2
        constant=module.SMA(n)
        for _ in range(n): value=constant.push(7)
        assert value==7
        declining=module.SMA(n)
        for x in range(n,0,-1): value=declining.push(x)
        assert value==(n+1)/2


def test_crossover_equality_persistence_and_volume_boundaries():
    assert module.crossover((1,1),(2,1))=='bullish'
    assert module.crossover((1,1),(0,1))=='bearish'
    assert module.crossover((2,1),(3,1)) is None
    assert module.crossover((0,1),(-1,1)) is None
    assert module.rvol(15,[10]*20)==(1.5,'confirmed')
    assert module.rvol(0,[10]*20)==(0.0,'unconfirmed')
    for value, history in [(None,[10]*20),(-1,[10]*20),(5,[0]*20),(5,[10]*19)]:
        assert module.rvol(value,history)==(None,'unavailable')
