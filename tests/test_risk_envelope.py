import unittest

from src.hca_backtest.risk_envelope import (
    RiskEnvelopeConfig,
    RiskEnvelopeError,
    derive_risk_envelope,
)


class RiskEnvelopeTest(unittest.TestCase):
    def test_derives_capped_leverage_when_liquidation_stays_outside_e_max(self):
        envelope = derive_risk_envelope(
            0.03,
            RiskEnvelopeConfig(max_leverage=20.0, liq_buffer=1.2, stop_buffer=1.1),
        )

        self.assertEqual(envelope.leverage, 20.0)
        self.assertAlmostEqual(envelope.stop_distance_fraction, 0.033)
        self.assertAlmostEqual(envelope.liquidation_distance_fraction, 0.046)
        self.assertGreater(envelope.stop_distance_fraction, envelope.e_max)
        self.assertGreater(envelope.liquidation_distance_fraction, envelope.stop_distance_fraction)

    def test_reduces_leverage_when_e_max_is_wider(self):
        envelope = derive_risk_envelope(
            0.08,
            RiskEnvelopeConfig(max_leverage=20.0, liq_buffer=1.2, stop_buffer=1.1),
        )

        self.assertEqual(envelope.leverage, 10.0)
        self.assertAlmostEqual(envelope.stop_distance_fraction, 0.088)
        self.assertAlmostEqual(envelope.liquidation_distance_fraction, 0.096)
        self.assertGreater(envelope.liquidation_distance_fraction, envelope.stop_distance_fraction)

    def test_rejects_when_no_leverage_can_keep_liquidation_outside_envelope(self):
        with self.assertRaises(RiskEnvelopeError):
            derive_risk_envelope(
                0.45,
                RiskEnvelopeConfig(max_leverage=20.0, liq_buffer=1.2, stop_buffer=1.1),
            )

    def test_rejects_invalid_buffers(self):
        with self.assertRaises(ValueError):
            RiskEnvelopeConfig(liq_buffer=1.0, stop_buffer=1.1)


if __name__ == "__main__":
    unittest.main()
