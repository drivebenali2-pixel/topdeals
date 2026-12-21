# TopDeals.me – mode d'emploi (version sans affiliation)

Tout est déjà configuré : **130 magasins** (10 par pays, 13 pays), sans affiliation, sans clé d'API, sans inscription chez les magasins. Tu n'as rien à remplir.

## Comment ça marche

1. Toutes les 2 heures, le robot (`collector.py`) passe sur chaque magasin.
2. Il lit le **plan du site (sitemap)** que le magasin publie pour les robots, et repère les fiches laptops, smartphones, montres connectées et AirPods.
3. Il lit 20 fiches par magasin à chaque passage, à tour de rôle, et note les prix.
4. Il calcule la vraie réduction par rapport au prix habituel (médiane sur 30 jours) et écrit `data/XX.json`.
5. Le site (`index.html`) affiche les offres.

Le robot respecte robots.txt, attend 5 secondes entre deux pages d'un même site, se présente honnêtement (TopDealsBot) et **ne contourne jamais un refus**. Un magasin qui refuse est simplement ignoré.

## Voir quels magasins fonctionnent

Ouvre **topdeals.me/status.html** après le premier passage :
- 🟢 magasin lu avec succès
- 🟡 site lisible, mais sans prix exploitable : il faudrait un lecteur sur mesure
- 🔴 le magasin refuse les robots ou ne répond pas

Attends-toi à beaucoup de 🔴 chez les géants (Amazon, Walmart, Coupang…). C'est normal.

## Mode démo automatique

`DEMO: "auto"` : un pays qui n'a encore aucune vraie offre montre des exemples fictifs avec le bandeau « Demo mode ». Dès qu'il y a de vraies offres, elles remplacent les exemples. Pour ne jamais montrer d'exemples, supprime la ligne `DEMO` dans `.github/workflows/update.yml` (ou dans `run.sh`).

Les vraies réductions apparaissent progressivement : tout de suite en « Unconfirmed » si le magasin indique un prix barré, puis en offre confirmée après 3 jours de relevés.

## Hébergement (le seul choix qui te reste)

**A. GitHub + Cloudflare Pages (gratuit, 2 comptes)** : dépôt public `topdeals`, Cloudflare Pages, puis remplacement des serveurs de noms de topdeals.me chez NovaHoster par ceux de Cloudflare.

**B. Hébergement NovaHoster (payant, aucun autre compte)** : une offre avec Python 3 et des tâches cron. Envoie tous les fichiers dans `public_html`, puis crée une tâche cron toutes les 2 heures :
`/bin/sh /home/TON_COMPTE/public_html/run.sh`
Le fichier `.htaccess` protège les fichiers internes.

## Fichiers

`index.html` le site · `disclosure.html` à propos / confidentialité · `status.html` état des magasins · `collector.py` le robot · `sources.json` les 130 magasins · `.github/workflows/update.yml` le lancement automatique (GitHub) · `run.sh` le lancement automatique (NovaHoster) · `PROMPT_GEMINI.md` un prompt prêt à copier si tu veux faire retravailler le design ailleurs.

## Changements par rapport à ta liste

Au Qatar, je n'ai pas trouvé de boutique en ligne qatarie pour Sharaf DG, iStyle, Techno Q et Mannai. Je les ai remplacés par Noon Qatar, iSpace (revendeur Apple), Electronyat et Digital Zone. Jumbo Electronics y est lu via son site JumboSouq.
