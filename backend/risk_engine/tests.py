from django.test import SimpleTestCase

from .risk_calculator import (
    calculate_weather_risk,
    classify_rain,
    classify_snow,
    classify_wind,
)


class RiskCalculatorTests(SimpleTestCase):
    def test_wind_threshold_boundaries(self):
        cases = [
            (24.99, "Low"),
            (25, "Moderate"),
            (34.99, "Moderate"),
            (35, "High"),
            (44.99, "High"),
            (45, "Severe"),
            (54.99, "Severe"),
            (55, "No Travel"),
        ]

        for wind_mph, expected in cases:
            with self.subTest(wind_mph=wind_mph):
                self.assertEqual(classify_wind(wind_mph, 0), expected)

    def test_rain_threshold_boundaries(self):
        cases = [
            (0.0999, "Low"),
            (0.10, "Moderate"),
            (0.2499, "Moderate"),
            (0.25, "High"),
            (0.4999, "High"),
            (0.50, "Severe"),
            (1.00, "Severe"),
            (1.0001, "No Travel"),
        ]

        for rain_inches, expected in cases:
            with self.subTest(rain_inches=rain_inches):
                self.assertEqual(classify_rain(rain_inches), expected)

    def test_snow_threshold_boundaries(self):
        cases = [
            (0.4999, "Low"),
            (0.5, "Moderate"),
            (0.9999, "Moderate"),
            (1.0, "High"),
            (1.9999, "High"),
            (2.0, "Severe"),
            (3.0, "Severe"),
            (3.0001, "No Travel"),
        ]

        for snow_inches, expected in cases:
            with self.subTest(snow_inches=snow_inches):
                self.assertEqual(classify_snow(snow_inches), expected)

    def test_load_specific_wind_rules(self):
        self.assertEqual(classify_wind(55, 0), "No Travel")
        self.assertEqual(classify_wind(45, 30001), "No Travel")
        self.assertEqual(classify_wind(45, 30000), "Severe")
        self.assertEqual(classify_wind(35, 40001), "Severe")
        self.assertEqual(classify_wind(35, 40000), "High")

    def test_missing_weather_is_unknown_and_ignored(self):
        cases = [
            ((None, 0.1, 0.5), "Moderate", "wind"),
            ((25, None, 2.0), "Severe", "rain"),
            ((35, 0.1, None), "High", "snow"),
        ]

        for measurements, expected_overall, missing_field in cases:
            with self.subTest(missing_field=missing_field):
                result = calculate_weather_risk(*measurements, 0)
                self.assertEqual(result["individual_risks"][missing_field], "Unknown")
                self.assertEqual(result["overall_risk"], expected_overall)

    def test_all_missing_weather_is_unknown(self):
        result = calculate_weather_risk(None, None, None, 0)

        self.assertEqual(result["overall_risk"], "Unknown")
        self.assertEqual(result["risk_score"], -1)
        self.assertEqual(
            result["individual_risks"],
            {"wind": "Unknown", "rain": "Unknown", "snow": "Unknown"},
        )

    def test_overall_risk_is_highest_known_risk(self):
        result = calculate_weather_risk(25, 0.5, 1.0, 0)

        self.assertEqual(result["individual_risks"], {
            "wind": "Moderate",
            "rain": "Severe",
            "snow": "High",
        })
        self.assertEqual(result["overall_risk"], "Severe")
        self.assertEqual(result["risk_score"], 3)

    def test_invalid_load_weights_are_rejected(self):
        invalid_values = [None, "heavy", -1, float("inf"), float("-inf"), float("nan")]

        for load_weight in invalid_values:
            with self.subTest(load_weight=load_weight):
                with self.assertRaises(ValueError):
                    calculate_weather_risk(0, 0, 0, load_weight)

    def test_invalid_weather_measurements_are_rejected(self):
        invalid_values = [
            "stormy",
            -0.01,
            float("inf"),
            float("-inf"),
            float("nan"),
        ]
        measurement_fields = ("wind", "rain", "snow")

        for field in measurement_fields:
            for value in invalid_values:
                measurements = {"wind": 0, "rain": 0, "snow": 0}
                measurements[field] = value
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValueError):
                        calculate_weather_risk(
                            measurements["wind"],
                            measurements["rain"],
                            measurements["snow"],
                            0,
                        )

    def test_boolean_measurements_are_rejected(self):
        with self.assertRaises(ValueError):
            calculate_weather_risk(True, 0, 0, 0)

        with self.assertRaises(ValueError):
            calculate_weather_risk(0, 0, 0, True)
