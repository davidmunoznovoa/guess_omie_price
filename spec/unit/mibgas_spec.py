from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from mamba import description, it
from openpyxl import Workbook

from guess_omie_price.cli import fetch_mibgas
from guess_omie_price.sources import mibgas
from guess_omie_price.sources.http import SourceError
from guess_omie_price.storage.sqlite import SQLiteStore

CAPTURE = datetime(2026, 12, 22, 16, tzinfo=UTC)
DAY = date(2026, 12, 22)


def workbook_bytes(year=2026, *, conflict=False, bad_header=False, bad_lead=False):
    """Reduced workbook reconstructed from real excerpt rows; not the original file."""
    wb = Workbook()
    wb.active.title = 'Definitions'
    index = wb.create_sheet('MIBGAS Indexes')
    index.append(['Delivery day', 'MIBGAS PVB Last Price Index Day-Ahead\n[EUR/MWh]',
                  'MIBGAS PVB Average Price Index Day-Ahead\n[EUR/MWh]',
                  'MIBGAS VTP Last Price Index Day-Ahead\n[EUR/MWh]',
                  'MIBGAS VTP Average Price Index Day-Ahead\n[EUR/MWh]', 'MIBGAS-ES Index\n[EUR/MWh]'])
    imbalance = wb.create_sheet('Prices PVB&VTP Imbalances Rates')
    imbalance.append(['Date', 'Zone', 'Weighted average price\n[EUR/MWh]',
                      'TSO highest purchase price for balancing actions\n[EUR/MWh]',
                      'TSO lowest sale price for balancing actions\n[EUR/MWh]',
                      'Marginal purchase price\n[EUR/MWh]', 'Marginal sales Price\n[EUR/MWh]'])
    trade = wb.create_sheet('Trading Data PVB&VTP')
    trade.append(['Trading day', 'Product', 'Place of delivery', 'Area', 'First Day Delivery',
                  'Last Day Delivery', 'Reference Price\n[EUR/MWh]', 'Auction Price\n[EUR/MWh]',
                  'Last Price\n[EUR/MWh]' if not bad_header else 'Wrong column'])
    if year == 2026:
        day = DAY
        index.append([day, 68.85, 67.93, 68.1, 67.35, None])
        imbalance.append([day, 'ES', 69.69, None, None, 71.78, 67.6])
        imbalance.append([day, 'PT', 67.35, None, None, 69.37, 65.33])
        for lead, price in [(1, 69.83), (2, 69.75), (3, None)]:
            target = day + timedelta(days=lead)
            if bad_lead and lead == 1:
                target += timedelta(days=1)
            trade.append([day, f'GDAES_D+{lead}', 'PVB', 'ES', target, target, None, price, None])
        trade.append([day, 'GWEES', 'PVB', 'ES', date(2026,12,25), date(2026,12,28), None, None, None])
        if conflict:
            index.append([day, 68.85, 1, None, None, None])
    else:
        day = date(year, 12, 31)
        prices = {2023: (31.58,31.42,31.08,30.41,31.32,29.5,30.3,30.84,31.18),
                  2024: (48.67,48.6,48.75,48.68,50.15,47.22,49.28,49.3,52.18),
                  2025: (27.79,27.86,28.17,29.03,29.9,28.16,28.59,28.93,28.96)}[year]
        lpi, api, index_price, avg, buy, sell, ref, auction, last = prices
        index.append([day, lpi, api, None, None, index_price])
        imbalance.append([day, 'ES', avg, None, None, buy, sell])
        target = day + timedelta(days=1)
        trade.append([day, 'GDAES_D+1', 'PVB', 'ES', target, target, ref, auction, last])
    # Mimic formatted blank rows/columns.
    trade.cell(row=20, column=30).number_format = '0.00'
    stream = BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue()


def reject(fn):
    try:
        fn()
    except (SourceError, ValueError):
        return
    raise AssertionError('Expected validation failure')


with description('MIBGAS workbooks'):
    with it('parses the three historical annual schemas and prices'):
        for year, expected in [(2023, 31.42), (2024, 48.6), (2025, 27.86)]:
            day = date(year, 12, 31)
            rows = mibgas.parse_workbook(workbook_bytes(year), day, day, CAPTURE)
            assert len(rows) == 6
            assert {r.indicator: r.value for r in rows}['pvb_api_day_ahead'] == expected
            assert all(r.published_at is None and r.available_at == CAPTURE for r in rows)

    with it('preserves partial opening prices and does not invent missing closing prices'):
        rows = mibgas.parse_workbook(workbook_bytes(), DAY, DAY + timedelta(days=3), CAPTURE)
        values = {r.indicator: r.value for r in rows}
        assert len(rows) == 7
        assert values['pvb_d1_auction_price'] == 69.83
        assert values['pvb_d2_auction_price'] == 69.75
        assert 'pvb_d1_reference_price' not in values and 'pvb_d3_auction_price' not in values
        assert 'mibgas_es_index' not in values
        assert values['pvb_weighted_average_price'] == 69.69
        assert all(r.zone == 'ES' for r in rows)

    with it('retains the gas delivery dates for sessions crossing years'):
        day = date(2026, 1, 1)
        rows = mibgas.parse_workbook(workbook_bytes(2025), day, day, CAPTURE, trading_only=True)
        assert len(rows) == 3
        assert {r.indicator: r.value for r in rows}['pvb_d1_reference_price'] == 28.59
        assert all(r.delivery_start.astimezone(mibgas.TZ).date() == day for r in rows)

    with it('handles the 23 and 25 hour gas days before the clock change'):
        for day, hours in [(date(2025,3,29),23), (date(2025,3,30),24), (date(2025,10,25),25), (date(2025,10,26),24)]:
            a,b = mibgas.gas_interval(day)
            assert b-a == timedelta(hours=hours)
            assert a.astimezone(mibgas.TZ).hour == b.astimezone(mibgas.TZ).hour == 6

    with it('rejects invalid files, missing headers, conflicting values and invalid lead'):
        for data in [b'<html>', workbook_bytes(conflict=True), workbook_bytes(bad_header=True), workbook_bytes(bad_lead=True)]:
            reject(lambda: mibgas.parse_workbook(data, DAY, DAY + timedelta(days=3), CAPTURE))
        assert mibgas.price_value(0) == 0
        assert mibgas.price_value(None) is None
        reject(lambda: mibgas.price_value(float('nan')))

    with it('reuses identical local captures and persists without duplicate versions'):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'MIBGAS_Data_2025.xlsx').write_bytes(workbook_bytes(2025))
            store = SQLiteStore(root/'db.sqlite3')
            store.initialize()
            day = date(2025,12,31)
            first = fetch_mibgas(store, day, day, cache_dir=root, local_only=True)
            second = fetch_mibgas(store, day, day, cache_dir=root, local_only=True)
            assert first == {'downloaded_years':0, 'cached_years':1, 'observations':6, 'inserted_versions':6}
            assert second['inserted_versions'] == 0
            assert not store.as_of('MIBGAS', 'pvb_api_day_ahead', 'ES', datetime(2025,12,30,12,tzinfo=UTC))

    with it('downloads the previous trading year and the delivery year once each'):
        with TemporaryDirectory() as directory:
            client = Mock()
            client.get.side_effect = [Mock(content=workbook_bytes(2025)), Mock(content=workbook_bytes())]
            source = mibgas.MibgasSource(client, directory, refresh=True)
            rows = list(source.fetch(date(2026,1,1), date(2026,1,1)))
            assert len(rows) == 3 and source.downloaded_years == 2
            assert client.get.call_args_list[0].args[0].endswith('MIBGAS_Data_2025.xlsx')
            assert client.get.call_args_list[1].kwargs['params'] == {'path':'AGNO_2026/XLS'}

    with it('rejects absent local files and does not overwrite good cache with invalid download'):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            client = Mock()
            source = mibgas.MibgasSource(client, root, local_only=True)
            reject(lambda: list(source.fetch(DAY,DAY)))
            client.get.assert_not_called()
            original = workbook_bytes()
            path = root/'MIBGAS_Data_2026.xlsx'
            path.write_bytes(original)
            client.get.return_value = Mock(content=b'<html>')
            source = mibgas.MibgasSource(client, root, refresh=True)
            reject(lambda: list(source.fetch(DAY, DAY)))
            assert path.read_bytes() == original
