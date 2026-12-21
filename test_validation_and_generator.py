import pytest

from spectrum.data_generator import SCENARIOS, generate_dataset
from spectrum.validation import ValidationError, csv_safe, parse_and_validate

GOOD = b"frequency_mhz,rssi_dbm,noise_dbm,bandwidth_mhz\n2437,-55,-95,20\n5180,-48,-96,80\n"


def test_generator_is_reproducible_and_flagged_simulated():
    a = generate_dataset(200, "balanced", 1)
    b = generate_dataset(200, "balanced", 1)
    assert a.equals(b)
    assert (a["data_source"] == "simulated").all()
    assert set(a["interference_level"]) <= {"Low", "Medium", "High"}


@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_every_scenario_generates_valid_rows(scenario):
    df = generate_dataset(300, scenario, 2)
    clean, report = parse_and_validate(df.to_csv(index=False).encode())
    assert report["rows_dropped"] == 0 and len(clean) == 300


def test_valid_minimal_file():
    clean, report = parse_and_validate(GOOD)
    assert len(clean) == 2 and "channel_utilization_pct" in report["missing_optional"]


def test_missing_required_column_rejected():
    with pytest.raises(ValidationError) as e:
        parse_and_validate(b"frequency_mhz,rssi_dbm\n2437,-50\n")
    assert "noise_dbm" in str(e.value)


def test_invalid_rows_dropped_and_reported():
    raw = GOOD + b"abc,-60,-95,20\n2462,-300,-95,20\n"
    clean, report = parse_and_validate(raw)
    assert len(clean) == 2 and report["rows_dropped"] == 2 and report["errors"]


def test_all_rows_invalid_rejected():
    with pytest.raises(ValidationError):
        parse_and_validate(b"frequency_mhz,rssi_dbm,noise_dbm,bandwidth_mhz\nx,y,z,w\n")


@pytest.mark.parametrize("raw", [b"", b"   \n", b"frequency_mhz,rssi_dbm,noise_dbm,bandwidth_mhz\n", b"\xff\xfe\x00bad"])
def test_empty_or_binary_files_rejected(raw):
    with pytest.raises(ValidationError):
        parse_and_validate(raw)


def test_row_limit_enforced():
    rows = b"\n".join([b"2437,-55,-95,20"] * 30)
    with pytest.raises(ValidationError):
        parse_and_validate(b"frequency_mhz,rssi_dbm,noise_dbm,bandwidth_mhz\n" + rows, max_rows=10)


def test_column_aliases_and_labels():
    raw = b"Freq MHz,RSSI,Noise,BW,Label\n2437,-55,-95,20,high\n"
    clean, report = parse_and_validate(raw)
    assert clean.loc[0, "interference_level"] == "High" and report["has_labels"]


def test_csv_injection_guard():
    assert csv_safe("=SUM(A1)") == "'=SUM(A1)"
    assert csv_safe("normal") == "normal"
