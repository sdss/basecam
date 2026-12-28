#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2020-01-12
# @Filename: test_models.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

from typing import Any

import astropy.io.fits
import astropy.table
import astropy.wcs
import numpy
import pytest

from basecam import models
from basecam.exceptions import CardError, CardWarning
from basecam.models import Card
from basecam.models.card import CardGroup, DefaultCard, WCSCards
from basecam.models.fits import Extension, FITSModel, HeaderModel


class MacroCardTest(models.MacroCard):
    def macro(self, exposure, context={}):
        return [
            ("KEYWORD1", 1, "The first card"),
            Card("KEYWORD2", 2),
            CardGroup([("KEYWORD3", 4), ("KEYWORD3", 4)]),
        ]


def test_fits_model():
    fits_model = models.FITSModel()

    assert len(fits_model) == 1
    assert fits_model[0].data == "raw"
    assert fits_model[0].header_model is None


def test_fits_model_to_hdu(exposure):
    fits_model = models.FITSModel()

    hdulist = fits_model.to_hdu(exposure)

    assert isinstance(hdulist, astropy.io.fits.HDUList)
    assert isinstance(hdulist[0], astropy.io.fits.PrimaryHDU)
    assert hdulist[0].header is not None
    assert hdulist[0].data is not None


@pytest.mark.parametrize("compressed", [True, "GZIP_1"])
def test_model_compressed(exposure, compressed):
    fits_model = models.FITSModel([models.Extension(data=None, compressed=compressed)])

    exposure.fits_model = fits_model
    hdulist = exposure.to_hdu()

    assert isinstance(hdulist[0], astropy.io.fits.PrimaryHDU)
    assert hdulist[0].data is None

    assert isinstance(hdulist[1], astropy.io.fits.CompImageHDU)
    assert hdulist[1].data is not None

    if compressed is True:
        assert fits_model[0].compressed == "GZIP_2"
    else:
        assert fits_model[0].compressed == compressed


def test_fits_model_multi_extension(exposure):
    fits_model = models.FITSModel(
        [
            models.Extension(data="none", name="FIRST"),
            models.Extension(data=None, name="SECOND"),
            models.Extension(data="raw"),
            models.Extension(data=numpy.zeros((10, 10))),
        ]
    )

    exposure.fits_model = fits_model
    hdulist = exposure.to_hdu()

    assert len(hdulist) == 4

    assert isinstance(hdulist[0], astropy.io.fits.PrimaryHDU)
    assert hdulist[0].name == "PRIMARY"
    assert hdulist[0].data is None

    assert isinstance(hdulist[1], astropy.io.fits.ImageHDU)
    assert hdulist[1].name == "SECOND"
    assert hdulist[1].data is not None

    assert isinstance(hdulist[2], astropy.io.fits.ImageHDU)
    assert hdulist[2].data is not None

    assert isinstance(hdulist[3], astropy.io.fits.ImageHDU)
    assert numpy.all(hdulist[3].data == numpy.zeros((10, 10)))


def test_fits_model_multi_extension_compressed(exposure):
    fits_model = models.FITSModel(
        [
            models.Extension(data=None, compressed=True),
            models.Extension(data=False, compressed=True),
        ]
    )

    exposure.fits_model = fits_model
    hdulist = exposure.to_hdu()

    assert len(hdulist) == 3

    assert isinstance(hdulist[0], astropy.io.fits.PrimaryHDU)
    assert hdulist[0].data is None

    assert isinstance(hdulist[1], astropy.io.fits.CompImageHDU)
    assert hdulist[1].data is not None

    assert isinstance(hdulist[2], astropy.io.fits.CompImageHDU)
    assert hdulist[2].data is None


def test_basic_header_model(exposure):
    basic_header_model = models.basic_header_model
    basic_header_model.append(MacroCardTest())
    basic_header_model.append(models.Card("TEST", "test"))

    header = basic_header_model.to_header(exposure)
    assert isinstance(header, astropy.io.fits.Header)
    assert "IMAGETYP" in header
    assert "TEST" in header


def test_header_model_insert(exposure):
    basic_header_model = models.basic_header_model
    basic_header_model.insert(0, Card("A", 1))

    header = basic_header_model.to_header(exposure)
    assert isinstance(header, astropy.io.fits.Header)
    assert header["A"] == 1


def test_header_invalid_card():
    with pytest.raises(CardError):
        basic_header_model = models.basic_header_model
        basic_header_model.insert(0, {})  # ty: ignore[invalid-argument-type]


def test_header_describe(exposure):
    basic_header_model = models.basic_header_model
    basic_header_model.append(MacroCardTest())
    basic_header_model.append(
        models.CardGroup(
            [
                Card("PARAM1", "A parameter"),
                ("PARAM2", "{__camera__.uid}", "Camera UID"),
                "VCAM",
            ]
        )
    )

    description = basic_header_model.describe()
    assert isinstance(description, astropy.table.Table)
    assert len(description) > 0

    assert "### MACRO" in description["name"]
    assert "PARAM2" in description["name"]
    assert description[description["name"] == "PARAM2"]["value"] != ""


def test_macro(exposure):
    macro = MacroCardTest(name="test_macro", use_group_title=False)

    cards = macro.evaluate(exposure)
    assert isinstance(cards, list)

    header = macro.to_header(exposure)
    assert isinstance(header, astropy.io.fits.Header)

    assert len(header) == 4
    assert header.cards["KEYWORD2"].comment == ""


def test_macro_with_group_title(exposure):
    macro = MacroCardTest(name="test_macro", use_group_title=True)
    header = macro.to_header(exposure)

    assert len(header) == 5

    assert header.cards[0].keyword == "COMMENT"
    assert header.cards[0].value == "######### test_macro #########"


def test_card_group(exposure):
    card_group = models.CardGroup(
        [Card("KEYW1", 1, "The first card"), ("KEYW2", 2)], name="card_group"
    )

    assert len(card_group) == 2
    assert isinstance(card_group[0], models.Card)
    assert isinstance(card_group[1], models.Card)

    assert card_group[0].name == "KEYW1"
    assert card_group[1].name == "KEYW2"

    header = card_group.to_header(exposure)
    assert isinstance(header, astropy.io.fits.Header)
    assert len(header) == 3  # Two cards plus the section title


def test_card_group_append(exposure):
    card_group = models.CardGroup([Card("KEYW1", 1, "The first card")])
    card_group.append(Card("KEYW2", 2))

    assert len(card_group) == 2
    assert card_group[1].name == "KEYW2"


def test_card_group_insert(exposure):
    card_group = models.CardGroup([Card("KEYW1", 1, "The first card")])
    card_group.insert(0, Card("KEYW2", 2))

    assert len(card_group) == 2
    assert card_group[0].name == "KEYW2"


def test_evaluate_callable(exposure):
    card = models.Card("testcall", value=lambda x, y: x + y, fargs=(1, 2))

    name, value, comment = card.evaluate(exposure)

    assert name == "testcall"
    assert comment == ""
    assert value == 3


def test_card_evaluate(exposure):
    card = Card("TESTCARD", value="2+2", evaluate=True)
    assert card.evaluate(exposure)[1] == 4


def test_card_default_evaluate(exposure):
    models.DEFAULT_CARDS["TESTCARD"] = models.DefaultCard(
        "TESTCARD",
        value="2+2",
        comment="",
        evaluate=True,
    )

    card = models.Card("TESTCARD")
    assert card.evaluate(exposure)[1] == 4


def test_default_card_overridden():
    card = models.Card("VCAM", value="a value")
    assert card.value == "a value"


def test_card_name_trimming():
    with pytest.warns(CardWarning):
        card = models.Card("AVERYLARGENAME", "value")

    assert card.name == "AVERYLAR"


@pytest.mark.parametrize(
    "value",
    [
        "{the_value}",
        "{__something__.attr}",
        "{__something__}",
    ],
)
def test_card_no_default(exposure, value):
    card = models.Card("MYCARD", value=value)

    with pytest.raises(ValueError) as err:
        card.evaluate(exposure=exposure)

    assert "The context does not include all the Card value placeholders" in str(err)


def test_card_default(exposure):
    card = models.Card("MYCARD", value="{some_value_not_passed}", default="a_default")
    result = card.evaluate(exposure=exposure)
    assert result.value == "a_default"


def test_default_card_default_value(exposure):
    del exposure.camera
    card = models.Card("CAMUID")
    assert isinstance(card, DefaultCard)
    assert card.evaluate(exposure).value == "NA"


def test_placeholder_fails_with_default(exposure):
    card = models.Card("MYCARD", value="{__exposure__.blah}", default="a_default")
    result = card.evaluate(exposure=exposure)
    assert result.value == "a_default"


def test_placeholder_fails_no_default(exposure):
    card = models.Card("MYCARD", value="{__exposure__.blah}")
    with pytest.raises(AttributeError):
        card.evaluate(exposure=exposure)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("true", True), ("false", False), ("TRUE", True)],
)
def test_autocast_boolean(value, expected, exposure):
    card = models.Card("MYCARD", value=value, autocast=True)
    assert card.evaluate(exposure).value == expected


def test_wcs_no_wcs(exposure):
    model = FITSModel([Extension(data=None, header_model=HeaderModel([WCSCards()]))])
    hdu = model.to_hdu(exposure)

    header = hdu[0].header
    assert "CRPIX1" in header
    assert header["CDELT1"] == 1.0
    assert "COMMENT" not in header


def test_wcs_with_wcs(exposure):
    exposure.wcs = astropy.wcs.WCS()
    exposure.wcs.wcs.cdelt[0] = 10

    model = FITSModel(
        [
            Extension(
                data=None, header_model=HeaderModel([WCSCards(use_group_title=True)])
            )
        ]
    )
    hdu = model.to_hdu(exposure)

    header = hdu[0].header
    assert "CRPIX1" in header
    assert header["CDELT1"] == 10.0

    assert "COMMENT" in header
    assert header["COMMENT"] == "{s:#^30}".format(s=" WCS information ")


def test_header_model_None(exposure):
    header_model = HeaderModel([Card("KEY1", 1), None, Card("KEY2", 2)])
    header = header_model.to_header(exposure)

    assert len(header) == 2


def test_header_model_tuple(exposure):
    header_model = HeaderModel([Card("KEY1", 1), ("KEY2", 2)])
    header = header_model.to_header(exposure)

    assert len(header) == 2
    assert header["KEY2"] == 2


def test_header_bad_default_card(exposure):
    with pytest.raises(CardError) as err:
        HeaderModel([Card("KEY1", 1), "BADCARD"])
    assert "is not a default card" in str(err)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("12", 12),
        ("-3.5", -3.5),
        ("1e3", 1000.0),
        ("a string", "a string"),
        ("none", "None"),
        ("None", "None"),
        (5, 5),
        ("0", 0),
        ("-5", -5),
        ("0.5", 0.5),
        # Identifiers that look like a number keep the format.
        ("0012", "0012"),
        ("12_34", "12_34"),
    ],
)
def test_autocast(exposure, value, expected):
    result = Card("MYCARD", value=value).evaluate(exposure).value
    assert result == expected
    assert type(result) is type(expected)


@pytest.mark.parametrize("identifier", ["0012", "12", "1E5", "none"])
def test_identifier_cards(exposure, mocker, identifier):
    for attr in ["name", "uid", "__version__"]:
        mocker.patch.object(exposure.camera, attr, identifier)

    header = HeaderModel(["CAMNAME", "CAMUID", "VCAM"]).to_header(exposure)
    assert list(header.values()) == [identifier] * 3


def test_no_autocast(exposure):
    assert Card("MYCARD", "0012", autocast=False).evaluate(exposure).value == "0012"


def test_card_type(exposure):
    assert Card("MYCARD", "5", type=float).evaluate(exposure).value == 5.0
    assert Card("MYCARD", "5", type=str).evaluate(exposure).value == "5"


@pytest.mark.parametrize("value", ["nan", "inf", "Infinity"])
def test_autocast_not_finite(exposure, value):
    # The documentation says that it falls back to a string.
    header = HeaderModel([Card("MYCARD", value)]).to_header(exposure)
    assert header["MYCARD"] == value


@pytest.mark.parametrize("value", [float("nan"), numpy.float32("inf")])
def test_not_finite_values(exposure, value):
    class NotFiniteMacro(models.MacroCard):
        def macro(self, exposure, context={}):
            return [("MACRO", value, "A comment")]

    cards: list[Any] = [
        Card("FUNC", lambda: value),
        Card("TYPE", "{value}", type=float),
        NotFiniteMacro(),
    ]
    header = HeaderModel(cards).to_header(exposure, context={"value": value})
    assert list(header.values()) == [str(value)] * 3
    assert header.comments["MACRO"] == "A comment"


@pytest.mark.parametrize("default", [0, False, ""])
def test_card_falsy_default(exposure, default):
    card = Card("MYCARD", value="{not_defined}", default=default)
    assert card.evaluate(exposure).value == default

    # The evaluation of the value fails, or its result is None.
    card = Card("MYCARD", value="{__exposure__.bad_attribute}", default=default)
    assert card.evaluate(exposure).value == default
    card = Card("MYCARD", value="None", default=default)
    assert card.evaluate(exposure).value == default


def test_card_none_default(exposure):
    assert Card("MYCARD", value="none", default=-1).evaluate(exposure).value == -1


def test_card_no_exposure():
    card = Card("MYCARD", "{date}", "A date")
    # The documentation says that the exposure can be None.
    result = card.evaluate(None, context={"date": "x"})  # ty: ignore[invalid-argument-type]
    assert result == ("MYCARD", "x", "A date")


def test_card_context(exposure):
    card = Card("MYCARD", "{a}{b}", context={"a": "x", "b": "y"})
    assert card.evaluate(exposure, context={"b": "z"}).value == "xz"

    # The context used to evaluate the card is not kept.
    assert card.context == {"a": "x", "b": "y"}
    assert card.evaluate(exposure).value == "xy"


def test_card_status(exposure):
    card = Card("CCDTEMP", "{__camera__.status[temperature]}")
    assert card.evaluate(exposure).value == 25


def test_card_fargs_template(exposure):
    def square(value):
        return float(value) ** 2

    exposure.exptime = 5
    card = Card("MYCARD", square, fargs=("{__exposure__.exptime}",))
    assert card.evaluate(exposure).value == 25


def test_card_callable_fails_with_default(exposure):
    def fails():
        raise OSError

    assert Card("MYCARD", fails, default="NA").evaluate(exposure).value == "NA"
    with pytest.raises(OSError):
        Card("MYCARD", fails).evaluate(exposure)


@pytest.mark.parametrize("name", ["EXPTIME", "exptime"])
def test_card_default_name(name):
    assert Card(name) is models.DEFAULT_CARDS["EXPTIME"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("EXPTIME", 1.0),
        ("EXPTIMEN", -999),
        ("STACK", 1),
        ("STACKFUN", "NA"),
        ("OBSTIME", "2026-01-01 00:00:37.000"),
        ("IMAGETYP", "object"),
        ("CAMNAME", "test_camera"),
        ("CAMUID", "DEV_12345"),
        ("VCAM", "0.1.0"),
    ],
)
def test_default_cards(exposure, name, expected):
    # The values for an exposure that has not been taken with BaseCamera.expose().
    exposure.obstime = "2026-01-01 00:00:00"
    assert Card(name).evaluate(exposure).value == expected


def test_header_model_default_card_lower_case(exposure):
    assert HeaderModel(["exptime"]).to_header(exposure)["EXPTIME"] == 1


def test_header_model_describe_none():
    description = HeaderModel([("A", 1), None]).describe()
    assert len(description) == 1


def test_header_model_order(exposure):
    header_model = HeaderModel([("A", 1), CardGroup([("B", 2), ("C", 3)]), ("D", 4)])
    header_model.append(("E", 5))
    header_model.insert(0, ("F", 6))
    assert list(header_model.to_header(exposure)) == ["F", "A", "B", "C", "D", "E"]


def test_header_model_group_title(exposure):
    header_model = HeaderModel([("A", 1), CardGroup([("B", 2)], name="group")])
    assert list(header_model.to_header(exposure)) == ["A", "COMMENT", "B"]


@pytest.mark.parametrize("compressed", [False, "RICE_1"])
async def test_group_title_file(exposure, tmp_path, compressed):
    # Astropy could move the comments when creating or writing the HDU.
    header_model = HeaderModel(
        [
            ("A", 1),
            CardGroup([("B", 2), ("C", 3)], name="group"),
            ("D", 4),
            WCSCards(use_group_title=True),
            ("E", 5),
        ]
    )
    exposure.fits_model = FITSModel(
        [Extension(header_model=header_model, compressed=compressed)]
    )
    await exposure.write(tmp_path / "test.fits")

    with astropy.io.fits.open(tmp_path / "test.fits") as hdul:
        header = hdul[-1].header
        keywords = list(header)
        start = keywords.index("A")
        assert keywords[start : start + 7] == ["A", "COMMENT", "B", "C", "D"] + [
            "COMMENT",
            "WCSAXES",
        ]
        assert keywords.index("E") > keywords.index("WCSAXES")
        assert "group" in header["COMMENT"][0]
        assert "WCS information" in header["COMMENT"][1]


def test_card_group_no_title(exposure):
    group = CardGroup([("B", 2)], name="group", use_group_title=False)
    assert list(group.to_header(exposure)) == ["B"]
    assert list(group.to_header(exposure, use_group_title=True)) == ["COMMENT", "B"]


def test_card_group_invalid_card():
    with pytest.raises(CardError, match="invalid card"):
        CardGroup([1])  # ty: ignore[invalid-argument-type]


def test_fits_model_context(exposure):
    header_model = HeaderModel([("A", "{a}"), ("B", "{b}")])
    model = FITSModel([Extension(header_model=header_model)], context={"a": 1, "b": 2})

    header = model.to_hdu(exposure, context={"b": 3})[0].header
    assert (header["A"], header["B"]) == (1, 3)
    assert model.context == {"a": 1, "b": 2}


def test_fits_model_context_not_shared():
    FITSModel().context["value"] = 1
    assert "value" not in FITSModel().context

    # The actor updates the context after creating the model.
    context = {}
    model = FITSModel(context=context)
    context["value"] = 1
    assert model.copy().context["value"] == 1


def test_fits_model_copy(exposure):
    model = FITSModel([Extension(name="A")])
    copy = model.copy()
    copy.append(Extension(name="B"))

    assert isinstance(copy, FITSModel)
    assert len(model) == 1


def test_fits_model_copy_extensions():
    context = {}
    group = CardGroup([("B", 2)], name="group")
    extension = Extension(
        name="A",
        header_model=HeaderModel([("A", 1), group, None]),
        compressed="HCOMPRESS_1",
        compression_params={"hcomp_scale": 2},
    )
    model = FITSModel([extension], context=context)

    copy = model.copy()
    assert copy[0].name == "A"
    assert copy[0].header_model is not None
    assert len(copy[0].header_model) == 3
    assert copy[0].header_model[1].name == "group"

    copy[0].compressed = False
    copy[0]._compression_params["hcomp_scale"] = 5
    copy[0].header_model.append(("C", 3))
    copy[0].header_model[1].append(("D", 4))

    assert extension.compressed == "HCOMPRESS_1"
    assert extension._compression_params == {"hcomp_scale": 2}
    assert extension.header_model is not None
    assert len(extension.header_model) == 3
    assert len(group) == 1

    # The actor updates the context of the original model.
    assert copy.context is context


async def test_exposure_header_model_not_shared(camera):
    # Some libraries add cards to the model of each exposure.
    for value in [1, 2]:
        exposure = await camera.expose(1)
        exposure.fits_model[0].header_model.append(("MYCARD", value))
        header = exposure.to_hdu()[0].header
        assert header["MYCARD"] == value
        assert header.count("MYCARD") == 1


def test_extension_compression_params(exposure, tmp_path):
    extension = Extension(
        compressed="HCOMPRESS_1", compression_params={"hcomp_scale": 2}
    )
    exposure.data = numpy.zeros((64, 64), dtype=numpy.int16)
    hdulist = FITSModel([extension]).to_hdu(exposure)
    hdulist.writeto(tmp_path / "test.fits")

    with astropy.io.fits.open(
        tmp_path / "test.fits", disable_image_compression=True
    ) as hdul:
        assert hdul[1].header["ZCMPTYPE"] == "HCOMPRESS_1"
        assert hdul[1].header["ZVAL1"] == 2


def test_extension_invalid_data(exposure):
    with pytest.raises(AssertionError, match="invalid data"):
        Extension(data="bad")  # ty: ignore[invalid-argument-type]


def test_extension_true_data(exposure):
    assert Extension(data=True).get_data(exposure) is exposure.data
