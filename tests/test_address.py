import ipaddress
import unittest

from pplab.address import (
    address_octets,
    decode_address,
    decimal_group,
    pixel_address,
    prefix_groups,
)


class AddressTests(unittest.TestCase):
    def test_prefix_groups(self):
        self.assertEqual(prefix_groups("2001:678:ed0:1225::/64"), ("2001", "678", "ed0", "1225"))
        self.assertEqual(prefix_groups("2001:0678:0ED0:1225::/64"), ("2001", "678", "ed0", "1225"))

    def test_site_examples(self):
        self.assertEqual(
            pixel_address(1280, 720, (0xDC, 0x00, 0x67)),
            "2001:678:ed0:1225:1280:720:dc00:6700",
        )
        self.assertEqual(
            pixel_address(1280, 720, (0x75, 0xB5, 0x4B)),
            "2001:678:ed0:1225:1280:720:75b5:4b00",
        )

    def test_decimal_group(self):
        self.assertEqual(decimal_group(1280), 0x1280)
        self.assertEqual(decimal_group(5), 0x0005)
        self.assertEqual(decimal_group(59), 0x0059)
        self.assertEqual(decimal_group(2559), 0x2559)

    def test_octets_match_text(self):
        for x, y, rgb in [(1280, 720, (0xDC, 0x00, 0x67)), (5, 42, (0, 255, 0)), (2559, 1439, (255, 255, 255))]:
            text = pixel_address(x, y, rgb)
            octets = address_octets(x, y, rgb)
            self.assertEqual(len(octets), 16)
            self.assertEqual(ipaddress.IPv6Address(octets), ipaddress.IPv6Address(text))
            self.assertEqual(decode_address(text), (x, y, rgb))

    def test_decode_rejects_bad_addresses(self):
        good = "2001:678:ed0:1225:1280:720:dc00:6700"
        with self.assertRaises(ValueError):
            decode_address(good.replace("6700", "6701"))  # reserved byte set
        with self.assertRaises(ValueError):
            decode_address("2001:678:ed0:1226:1280:720:dc00:6700")  # prefix
        with self.assertRaises(ValueError):
            decode_address("2001:678:ed0:1225:1280:720:dc00:6700:0")  # syntax
        with self.assertRaises(ValueError):
            pixel_address(2560, 0, (0, 0, 0))
        with self.assertRaises(ValueError):
            decode_address("2001:678:ed0:1225:9999:0:0000:0000")


if __name__ == "__main__":
    unittest.main()
