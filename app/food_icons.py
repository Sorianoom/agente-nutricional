"""Which drawing (app/static/food/<name>.webp) goes with a food, from its name and catalogue category."""

import re
import unicodedata

DEFAULT = "bowl"

# The first pattern found at the start of a word wins, so the specific ones go first.
BY_NAME: list[tuple[str, str]] = [
    (r"tomate (frito|triturado)|salsa|ketchup|mostaza|mayonesa|caldo|sopa|mermelada|miel\b", "jar"),
    (r"aceite|vinagre|zumo|cerveza|vino\b|conac|ron\b|agua\b|refresco", "bottle"),
    (
        r"atun.*(lata|enlatad|conserva|natural|agua)|maiz|garbanzo|lenteja|alubia|judias? (blanca|pinta)",
        "can",
    ),
    (r"crema de cacahuete|cacahuete|nuez|nueces|almendra|pistacho|anacardo|avellana|semilla|especia", "jar"),
    (r"oregano|comino|pimienta|pimenton|sal\b|canela|azucar", "jar"),
    (r"pan\b|tosta|croissant|bolleria|galleta|tortita|fajita|bizcocho|rebanada|biscote", "bread"),
    (r"pizza|lasana|guiso|sopa|ensalada preparada", "bowl"),
    (r"arroz|quinoa|cuscus", "rice"),
    (r"macarr|espiral|espagueti|pasta|fideo|tallarin|noqui", "pasta"),
    (r"avena|cereal|muesli|granola|harina|copos", "grain"),
    (r"queso (fresco|batido|tipo burgos|untable)|requeson|skyr|cottage", "tub"),
    (r"queso|mozzarella|parmesano|burrata", "cheese"),
    (r"yogur|kefir|postre|natilla|flan|gelatina|helado", "yogurt"),
    (r"leche|bebida (de|vegetal)|nata\b|batido", "milk"),
    (r"huevo|clara", "egg"),
    (r"jamon|lomo embuchado|embutido|pavo.*(loncha|cocido)|chorizo|salchichon|bacon|mortadela|cecina", "ham"),
    (
        r"salmon|merluza|atun|bacalao|dorada|lubina|pescad|sardina|trucha|gamba|langostino|marisco|mejill",
        "fish",
    ),
    (r"pollo|pechuga|pavo|ternera|cerdo|lomo|solomillo|carne|hamburguesa|conejo|cordero|buey|vacuno", "meat"),
    (r"chocolate|cacao", "choc"),
    (r"guacamole|aguacate", "avocado"),
    (r"tomate|fresa|cereza|frambuesa|arandano", "tomato"),
    (r"platano|banana", "banana"),
    (r"kiwi|lima\b|limon", "kiwi"),
    (r"manzana|pera|melocoton|naranja|mandarina|uva|fruta", "apple"),
    (r"patata|boniato|champinon|seta", "potato"),
    (r"zanahoria|calabaza", "carrot"),
    (r"brocoli|coliflor|coles|col\b", "broccoli"),
    (r"calabacin|pepino|berenjena|zucchini", "zucchini"),
    (r"pimiento (verde|italiano)", "gpepper"),
    (r"pimiento", "pepper"),
    (r"cebolla|cebolleta|puerro", "onion"),
    (r"ajo\b", "garlic"),
    (r"espinaca|lechuga|rucula|canonigo|judia|perejil|cilantro|esparrago|guisante|acelga|verdura", "leaf"),
    (r"hummus", "tub"),
]
BY_CATEGORY: list[tuple[str, str]] = [
    (r"yogur|bifidus|postre|flan|helado", "yogurt"),
    (r"queso", "cheese"),
    (r"leche", "milk"),
    (r"pescado|marisco|mejillones|salazones", "fish"),
    (r"jamon|embutido|chopped|bacon|pate", "ham"),
    (r"aves|carne|cerdo|vacuno|conejo|hamburguesas|empanados", "meat"),
    (r"pan\b|bolleria|tortitas|galletas|picos", "bread"),
    (r"verdura|lechuga", "leaf"),
    (r"fruta\b|naranja", "apple"),
    (r"arroz", "rice"),
    (r"pasta", "pasta"),
    (r"legumbres|conservas", "can"),
    (r"cereales|harina", "grain"),
    (r"aceite|zumo|refresco|agua|cerveza|vino", "bottle"),
    (r"salsas|especias|frutos secos|mermelada|aceitunas", "jar"),
    (r"chocolate|cacao|golosinas", "choc"),
]


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def icon_for(name: str, category: str | None = None) -> str:
    for text, rules in ((name, BY_NAME), (category or "", BY_CATEGORY)):
        plain = _plain(text)
        for pattern, icon in rules:
            if re.search(rf"\b(?:{pattern})", plain):
                return icon
    return DEFAULT
