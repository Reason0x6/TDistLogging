from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from distillery.models import Batch, FermentationRecord, ProductRecord, TotalsRecord
from tdist.search import search_batches


class BatchIndexPaginationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for n in range(1, 24):
            Batch.objects.create(batch_number=n, recipe=f"Recipe {n}")

    def test_first_page_shows_ten_newest(self):
        response = self.client.get(reverse('index'))
        numbers = [b.batch_number for b in response.context['batches']]
        self.assertEqual(numbers, list(range(23, 13, -1)))

    def test_later_pages_reach_every_batch(self):
        seen = []
        for page in (1, 2, 3):
            response = self.client.get(reverse('index'), {'page': page})
            seen += [b.batch_number for b in response.context['batches']]
        self.assertEqual(sorted(seen), list(range(1, 24)))

    def test_out_of_range_page_falls_back_to_last_page(self):
        response = self.client.get(reverse('index'), {'page': 99})
        self.assertEqual(response.context['page_obj'].number, 3)

    def test_search_results_are_paginated_and_keep_query_in_links(self):
        response = self.client.get(reverse('index'), {'q': 'recipe'})
        self.assertEqual(response.context['page_obj'].paginator.count, 23)
        self.assertEqual(len(response.context['batches']), 10)
        self.assertContains(response, '?q=recipe&page=2')


class FuzzySearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ferm = FermentationRecord.objects.create(
            to_field="Tank Three", start_date=date(2026, 3, 14), sg_start=1.065,
            notes="Added extra molasses",
        )
        totals = TotalsRecord.objects.create(hearts_to_storage_location="Barrel B7")
        ProductRecord.objects.create(totals_record=totals, product_name="Spiced Rum", final_l=Decimal("12.50"))
        cls.rum = Batch.objects.create(batch_number=41, recipe="Dark Rum", fermentation=ferm, totals=totals)
        cls.whiskey = Batch.objects.create(batch_number=42, recipe="Single Malt Whiskey", notes="peated barley")
        cls.gin = Batch.objects.create(batch_number=43, recipe="London Dry Gin")

    def search(self, q):
        return [b.batch_number for b in search_batches(q)]

    def test_matches_batch_fields(self):
        self.assertEqual(self.search("malt"), [42])
        self.assertEqual(self.search("peated"), [42])
        self.assertEqual(self.search("43"), [43])

    def test_matches_linked_record_fields(self):
        self.assertEqual(self.search("molasses"), [41])      # fermentation notes
        self.assertEqual(self.search("tank three"), [41])    # fermentation to_field
        self.assertEqual(self.search("barrel b7"), [41])     # totals location
        self.assertEqual(self.search("spiced"), [41])        # product name
        self.assertEqual(self.search("12.5"), [41])          # decimal, normalised
        self.assertEqual(self.search("1.065"), [41])         # float SG

    def test_matches_dates_in_iso_and_australian_format(self):
        self.assertEqual(self.search("2026-03-14"), [41])
        self.assertEqual(self.search("14/03/2026"), [41])
        self.assertEqual(self.search("march"), [41])

    def test_tolerates_typos(self):
        self.assertEqual(self.search("whiksey"), [42])
        self.assertEqual(self.search("molases"), [41])
        self.assertEqual(self.search("londn"), [43])

    def test_every_word_must_match(self):
        self.assertEqual(self.search("dark rum"), [41])
        self.assertEqual(self.search("rum whiskey"), [])

    def test_short_words_and_numbers_are_not_fuzzy(self):
        self.assertEqual(self.search("gun"), [])
        self.assertEqual(self.search("1.066"), [])

    def test_case_insensitive_and_exact_matches_rank_first(self):
        self.assertEqual(self.search("GIN"), [43])
        Batch.objects.create(batch_number=44, recipe="Whisky blend")
        self.assertEqual(self.search("whiskey")[0], 42)
