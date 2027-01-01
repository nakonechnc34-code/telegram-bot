import unittest
from public_employee_browser_operator import exact_location
class Location(unittest.TestCase):
    def test_exact_relative(self):
        self.assertTrue(exact_location(b"HTTP/2 303\r\nlocation: /mobile\r\n\r\n","/mobile"))
        self.assertTrue(exact_location(b"HTTP/1.1 303 See Other\r\nLocation:\t/mobile\r\n\r\n","/mobile"))
    def test_no_absolute_duplicate_or_changed_path(self):
        for value in (b"Location: https://wokkeruser.ru/mobile\r\n",b"Location: /Mobile\r\n",b"Location: /mobile?x=1\r\n",b"Location: /mobile\r\nLocation: /mobile\r\n",b"Location: /mobile\r\nLocation: https://elsewhere.invalid\r\n",b""):
            self.assertFalse(exact_location(value,"/mobile"))
if __name__=="__main__":unittest.main()
