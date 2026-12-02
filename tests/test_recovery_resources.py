import json
import sqlite3
import pytest
from argus.artifacts import write_json
from argus.storage import Store


def test_atomic_json_and_invalid_data(tmp_path):
    p=write_json(tmp_path/'nested','result.json',{'name':'नमस्ते'})
    assert json.loads(p.read_text(encoding='utf-8')) == {'name':'नमस्ते'}
    with pytest.raises(ValueError): write_json(p.parent,p.name,{'bad':float('nan')})
    assert json.loads(p.read_text(encoding='utf-8')) == {'name':'नमस्ते'}
    assert not list(p.parent.glob('.argus-*.tmp'))
    write_json(p.parent,p.name,{'repeat':True})
    with pytest.raises(ValueError): write_json(p.parent,'../bad.json',{})


def test_store_closes_and_rolls_back_on_failure(tmp_path):
    path=tmp_path/'test.sqlite'
    with pytest.raises(RuntimeError):
        with Store(path) as store:
            with store.transaction():
                store.put_instrument({'id':'one'})
                raise RuntimeError('simulated write failure')
    with pytest.raises(sqlite3.ProgrammingError): store.db.execute('select 1')
    with Store(path) as reopened:
        assert reopened.count('instruments') == 0
    path.unlink()
