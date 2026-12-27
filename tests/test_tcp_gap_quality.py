"""TCP-gap policy regression tests; generated traces are not hardware evidence."""
import importlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'pc'), *sys.path]):
    metadata = importlib.import_module('extract_metadata')
    tools = importlib.import_module('capture_tools')


def gap_row(client='1', server='1', ack='', stream='0', spurious=''):
    return dict(zip(metadata.GAP_FIELDS, (stream, client, server, ack, spurious)))


def write_trace(path, repaired, ack_before_repair=False):
    client, server = bytes([192, 0, 2, 1]), bytes([192, 0, 2, 2])
    def packet(forward, seq, ack, flags, payload=b''):
        source, target = (client, server) if forward else (server, client)
        ports = (40000, 8883) if forward else (8883, 40000)
        tcp = struct.pack('!HHIIBBHHH', *ports, seq, ack, 0x50, flags, 8192, 0, 0) + payload
        ip = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0, source, target)
        return ip + tcp
    packets = [packet(True, 100, 0, 2), packet(False, 500, 101, 18),
               packet(True, 101, 501, 16), packet(True, 101, 501, 24, b'ABCDE'),
               packet(False, 501, 106, 16), packet(True, 111, 501, 24, b'KLMNO'),
               packet(False, 501, 116 if ack_before_repair else 106, 16)]
    if repaired:
        packets += [packet(True, 106, 501, 24, b'FGHIJ'), packet(False, 501, 116, 16)]
    with path.open('wb') as stream:
        stream.write(struct.pack('<IHHIIII', 0xA1B2C3D4, 2, 4, 0, 0, 65535, 101))
        for index, value in enumerate(packets):
            stream.write(struct.pack('<IIII', 1, index * 10000, len(value), len(value)))
            stream.write(value)


class TCPGapQualityTests(unittest.TestCase):
    def test_only_complete_unacknowledged_holes_can_be_explained(self):
        for rows, expected in (([gap_row()], True), ([gap_row(client='2')], False),
                               ([gap_row(server='2')], False), ([gap_row(ack='1')], False),
                               ([gap_row(spurious='1')], False), ([], False),
                               ([gap_row(), gap_row(client='2', stream='1')], False)):
            with self.subTest(rows=rows), patch.object(metadata, 'field_rows', return_value=rows):
                result = metadata.tcp_gap_quality('tool', 'capture', None, {})
            self.assertEqual(result['ok'], expected)

    def test_invalid_or_missing_coverage_fails_closed(self):
        for row in (gap_row(client=''), gap_row(server='missing'), gap_row(client='1,2'),
                    gap_row(stream='bad'), {}, gap_row(client='-1')):
            with self.subTest(row=row), patch.object(metadata, 'field_rows', return_value=[row]):
                with self.assertRaises(tools.CaptureError):
                    metadata.tcp_gap_quality('tool', 'capture', None, {})

    def test_extraction_preserves_flags_and_other_capture_gates(self):
        config = tools.CaptureConfig('test', '192.0.2.1', '192.0.2.2')
        lifecycle = dict(state='closed', forced_stop=False, returncode=0, stop_requested=True,
                         ready_observed=True, recording_complete=True, packets_dropped=0, packets_captured=1)
        row = dict.fromkeys(metadata.READ_FIELDS, '')
        row.update({'frame.time_epoch': '1000', 'ip.src': config.pico_ip, 'ip.dst': config.broker_ip,
                    'tcp.srcport': '40000', 'tcp.dstport': '8883', 'tcp.stream': '0', 'ip.len': '60',
                    'tcp.len': '20', 'tcp.flags': '0x0018', 'frame.cap_len': '60', 'frame.len': '60',
                    'ip.flags.mf': '0', 'ip.frag_offset': '0', 'tcp.analysis.lost_segment': '1'})
        coverage = [gap_row()]
        def fields(tool, capture, config, names, env, display_filter=None):
            if names == metadata.READ_FIELDS:
                return [row]
            if names == metadata.GAP_FIELDS:
                return coverage
            return [{'frame.number': '1'}]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            capture = directory / 'raw.pcap'
            capture.write_bytes(b'fixture')
            with patch.object(tools.CaptureConfig, 'validate'), \
                    patch.object(metadata, 'run_tool', return_value='version'), \
                    patch.object(metadata, 'tool_path', return_value='tool'), \
                    patch.object(metadata, 'field_rows', side_effect=fields), \
                    patch.object(metadata, 'tls_quality', return_value={'ok': True}):
                report = metadata.extract(capture, directory, config, lifecycle)
                self.assertTrue(report['ok'])
                self.assertEqual(report['missing_segments'], 1)
                self.assertEqual(report['unexplained_tcp_gaps'], 0)
                self.assertEqual(set(metadata.read_metadata(directory / 'metadata_only/packets.csv')[0]),
                                 set(metadata.COLUMNS))
                for bad in (gap_row(client='2'), gap_row(ack='1'), gap_row(spurious='1')):
                    coverage[:] = [bad]
                    report = metadata.extract(capture, directory, config, lifecycle)
                    self.assertFalse(report['ok'])
                    self.assertFalse((directory / 'metadata_only/packets.csv').exists())
                coverage[:] = [gap_row()]
                for changes in ({'packets_dropped': 1}, {'state': 'failed'}, {'forced_stop': True}):
                    report = metadata.extract(capture, directory, config, dict(lifecycle, **changes))
                    self.assertFalse(report['ok'])
                row['frame.cap_len'] = '40'
                self.assertFalse(metadata.extract(capture, directory, config, lifecycle)['ok'])
                row['frame.cap_len'], row['ip.flags.mf'] = '60', '1'
                self.assertFalse(metadata.extract(capture, directory, config, lifecycle)['ok'])


class TCPGapRuntimeTests(unittest.TestCase):
    def test_real_dissector_distinguishes_repaired_missing_and_unseen_acked_bytes(self):
        try:
            tool = tools.tool_path('tshark')
        except tools.CaptureError:
            self.skipTest('TShark unavailable')
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = tools.CaptureConfig('', '192.0.2.1', '192.0.2.2')
            env = tools.isolated_environment(directory)
            for repaired, ack_before, expected in ((True, False, True), (False, False, False),
                                                    (True, True, False)):
                with self.subTest(repaired=repaired, ack_before_repair=ack_before):
                    capture = directory / 'trace.pcap'
                    write_trace(capture, repaired, ack_before)
                    raw = metadata.field_rows(tool, capture, config, metadata.READ_FIELDS, env)
                    _, flags = metadata.normalize(raw, config)
                    self.assertEqual(flags['missing_segments'], 1)
                    review = metadata.tcp_gap_quality(tool, capture, config, env)
                    self.assertEqual(review['ok'], expected, review)
                    if ack_before:
                        self.assertGreater(review['spurious_retransmissions'], 0)


if __name__ == '__main__':
    unittest.main()
