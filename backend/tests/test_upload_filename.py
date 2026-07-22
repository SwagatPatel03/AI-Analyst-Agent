import unittest
from uuid import UUID

from app.utils.helpers import generate_upload_filename


class UploadFilenameTests(unittest.TestCase):
    def test_upload_filename_is_exactly_a_uuid(self):
        filename = generate_upload_filename()

        self.assertEqual(str(UUID(filename)), filename)

    def test_upload_filenames_are_unique(self):
        self.assertNotEqual(generate_upload_filename(), generate_upload_filename())


if __name__ == "__main__":
    unittest.main()
