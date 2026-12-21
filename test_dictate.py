import unittest
from unittest.mock import Mock, patch

import dictate


class MixedDictationTests(unittest.TestCase):
    def copied(self, interim, final):
        app = dictate.Dictation(Mock())
        job = dictate.Recording()
        for text in (*interim.splitlines(), final):
            lines = ['──────', '> ' + text, '──────', 'Finishing up...']
            job._settled(lines, '\n'.join(lines))
        job.text = final
        clipboard = []
        with patch.object(dictate.pyperclip, 'copy', clipboard.append):
            app._complete(job)
        return clipboard

    def test_english_survives_arabic_final_rewrite(self):
        interim = 'عليّ عمل تعديل في الكود باستخدام Python وبعدين نرفع المشروع على GitHub'
        final = 'أريد عمل تعديل في الكود باستخدام بايثون وبعدين نرفع المشروع على جيت هاب.'
        expected = 'أريد عمل تعديل في الكود باستخدام Python وبعدين نرفع المشروع على GitHub.'
        self.assertEqual(self.copied(interim, final), [expected])

    def test_terms_recognized_in_different_previews(self):
        interim = 'افتح Docker عندك\nافتح دوكر عندك وشغل Redis'
        final = 'افتح دوكر عندك وشغل ريديس.'
        self.assertEqual(self.copied(interim, final), ['افتح Docker عندك وشغل Redis.'])

    def test_only_whole_known_names_change_without_english_preview(self):
        arabic = 'افتح جيت لاب وجرب الكود البايثوني على جوجل كروم.'
        self.assertEqual(self.copied(arabic, arabic), ['افتح GitLab وجرب الكود البايثوني على Google Chrome.'])

    def test_dropped_english_keeps_its_place_and_punctuation(self):
        for interim, final, expected in [
            ('عايز افتح Visual Studio Code دلوقتي', 'عايز افتح دلوقتي.', 'عايز افتح Visual Studio Code دلوقتي.'),
            ('هنرفع المشروع على GitHub', 'هنرفع المشروع على؟', 'هنرفع المشروع على GitHub؟'),
        ]:
            with self.subTest(interim=interim):
                self.assertEqual(self.copied(interim, final), [expected])

    def test_do_not_overwrite_corrections_or_invent_a_translation(self):
        for interim, final in [
            ('هنرفع المشروع على Get', 'هنرفع المشروع على GitHub.'),
            ('عايز افتح البرنامج', 'عايز أفتح البرنامج.'),
            ('I', 'أنا عايز أفتح البرنامج.'),
            ('هنستخدم Python', 'هنستخدم الإصدار الجديد من البرنامج.'),
            ('عايز أفتح Word', 'عايز أفتح الملف.'),
            ('هنشتغل على Python', 'هنشتغل على Python 3.13.'),
        ]:
            with self.subTest(interim=interim):
                self.assertEqual(self.copied(interim, final), [final])
