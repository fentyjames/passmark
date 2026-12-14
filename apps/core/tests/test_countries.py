import unittest
from django.test import RequestFactory, TestCase
from apps.core.countries import ALL_COUNTRIES, get_country_list, DEFAULT_COUNTRY
from apps.core.context_processors import countries as countries_context_processor


class CountriesTestCase(TestCase):
    def test_default_country_is_sierra_leone(self):
        self.assertEqual(DEFAULT_COUNTRY, 'Sierra Leone')

    def test_country_list_has_sierra_leone_first(self):
        countries = get_country_list()
        self.assertGreater(len(countries), 150)
        self.assertEqual(countries[0], 'Sierra Leone')
        # All elements after Sierra Leone are sorted alphabetically
        rest = countries[1:]
        self.assertEqual(rest, sorted(rest))
        self.assertIn('Liberia', rest)
        self.assertIn('Guinea', rest)
        self.assertIn('Ghana', rest)
        self.assertIn('Nigeria', rest)
        self.assertIn('United States', rest)
        self.assertIn('United Kingdom', rest)

    def test_countries_context_processor(self):
        factory = RequestFactory()
        request = factory.get('/')
        ctx = countries_context_processor(request)
        self.assertIn('all_countries', ctx)
        self.assertIn('default_country', ctx)
        self.assertEqual(ctx['default_country'], 'Sierra Leone')
        self.assertEqual(ctx['all_countries'][0], 'Sierra Leone')

    def test_country_options_partial_rendering(self):
        from django.template.loader import render_to_string
        rendered = render_to_string('partials/_country_options.html', {
            'all_countries': get_country_list(),
            'default_country': DEFAULT_COUNTRY,
        })
        self.assertIn('<option value="Sierra Leone" selected>Sierra Leone</option>', rendered)
        self.assertIn('<option value="Ghana">Ghana</option>', rendered)
        self.assertIn('<option value="Nigeria">Nigeria</option>', rendered)
        self.assertIn('<option value="United States">United States</option>', rendered)


