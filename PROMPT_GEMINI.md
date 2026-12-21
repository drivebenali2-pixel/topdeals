Tu es un développeur front-end. Améliore le design du fichier `index.html` ci-joint (site de bons plans TopDeals.me), **sans rien casser**.

Contraintes à respecter absolument :
- Un seul fichier HTML autonome (CSS et JavaScript à l'intérieur), aucune bibliothèque externe, aucun framework.
- Garde le chargement des données tel quel : `fetch("data/" + PAYS + ".json")`, avec les champs `title, url, image, store, brand, category, price, was, save, discount, tier, confirmed, lowest`, et à la racine `currency, updated, demo, deals`.
- Garde toutes les fonctions : 13 pays (liste déroulante), onglets de catégories (All, Laptops, Smartphones, Smartwatches, AirPods), recherche, filtres (palier 40/30/20/10 %, prix min/max, marque, magasin, « Lowest in 30 days », « Confirmed deals »), tri (plus grosse réduction, plus grosse économie, prix croissant, prix décroissant), 30 offres puis bouton « Show more deals », bandeau « Demo mode » quand `demo` vaut true, icône de catégorie quand l'image manque.
- Sécurité : n'utilise jamais `innerHTML` avec des données venant du JSON (textes de magasins). Utilise `textContent`. N'accepte que les liens en http(s).
- Les liens « View Deal » gardent `target="_blank" rel="nofollow noopener noreferrer"`.
- Mode clair/sombre automatique, adapté au téléphone, accessible (contrastes, labels).
- Pas de logo ni de marque d'un magasin existant : couleurs bleu et jaune, style propre et moderne.
- Garde le lien vers `disclosure.html` en bas de page.

Rends le fichier `index.html` complet, prêt à remplacer l'ancien.
