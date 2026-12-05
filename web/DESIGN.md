# MissTram, charte de direction artistique

Version de consolidation (lead art director), issue de trois revues et de la direction du propriétaire.
Règle d'arbitrage : la direction du propriétaire prime sur toute revue. Une règle qui ajoute du bruit est retirée.

## 1. Principe

Un seul motif : le carré. Chat pixel MissTram (casquette de contrôleur bleu marine), tramway pixel, gares en carrés, jauge de foule à cinq carrés.
Fond papier, encre, couleurs officielles des lignes. Pas de dégradé, pas de verre, pas d'emoji, pas de point d'exclamation. Texte d'interface en français, casse de phrase.
Calme, sobre, pratique. Aucune information qui ne sert pas la décision.

## 2. Tokens

Couleurs (définies dans minimal.css, à conserver) :
- `--papier` #f7f7f4 : fond. `--blanc` #ffffff : cartes, bandeaux.
- `--encre` #10173a : texte principal, traits forts, zone du concert.
- `--gris` #5d6585 : texte secondaire (contraste environ 5,2:1 sur papier). Remplace tout usage de texte en `--pale`.
- `--pale` #9aa0b8 : décoratif uniquement (filets, états désactivés). Jamais pour du texte utile.
- `--trait` #e4e5ec : séparateurs. `--trait-fort` #cfd2df : contours de contrôles.
- `--bleu` #2338d9 : action secondaire (lien, bouton texte).

Couleur d'état de la carte (une seule signification chacune) :
- Calme (on se vide) : `--calme` #6f7fe8 (remplace #b9c3f8, trop pâle sur papier).
- Habituel : aucune couleur de remplissage. Point d'encre à 35 % d'opacité.
- Chargé (plus 25 % à 60 %) : `--charge` #ff8005, rempli, contour papier.
- Débordé (plus de 60 %) : `--deborde` #b3300a, rempli, contour papier. Rouge réservé à cet état seul.
- Orange réservé aux gares qui se remplissent. Ni texte courant ni badge de compteur ne prend l'orange.
- Texte orange : `--orange-texte` #b44d00 (contraste environ 5,2:1). L'orange vif #ff8005 reste pour les aplats uniquement.

Couleurs des lignes : officielles, mais en retrait (voir section carte).

Typographie : une famille (système, `-apple-system`), poids 400, 550, 650, 700. Tailles : corps 14 px, petit 12 px, micro 10,5 px (majuscules, interlettrage .06em). Titre de carte 24 px pour l'heure. Nombres en chiffres tabulaires. Espace de milliers fine insécable (fr-FR), jamais de séparateur brut (1868820 interdit).

Espacement : grille de 4 px. Gap vertical 14 px dans une colonne, 6 px entre un titre et son contenu, filet 1 px `--trait` entre blocs.

Motion : calme, en boucle lente uniquement (tramway). Durées 0,2 à 0,35 s, courbe `--ressort` existante. Un seul anneau pulsant, sur la gare sélectionnée ou la plus chargée ; durée 3,2 s, pas de boucle sur plusieurs gares. Respect de `prefers-reduced-motion`.

## 3. Carte (map)

- Gares ordinaires (ratio < 1,25) : point d'encre de 1,6 unité, opacité .35, sans contour, sans étiquette. Jamais de carré gris plein.
- Gares chargées (1,25 à 1,6) : carré orange `--charge`, taille `(3,4 + 2,2 × min(ratio − 1, 1)) × unité`, contour papier 1,2 unité.
- Gares débordées (1,6 et plus) : carré `--deborde`, même taille, même contour.
- Halo sous chaque gare chargée : cercle de rayon `s × 2,4`, remplissage `rgb(255 128 5 / .16)` (débordée : `rgb(179 48 10 / .14)`).
- Lignes : trait 1,1 unité, opacité .22 (métro .28). Pendant un scénario (concert, match, panne), les lignes non concernées passent à .12.
- Zone du lieu (concert) : remplissage nul, contour encre à .5, tirets 3 5. Pas d'orange sur la zone.
- Ligne coupée : tirets 2 4, trait encre à .9. Ses gares : carré creux (remplissage papier, contour encre 1 unité). La couleur rouge n'est pas utilisée pour une ligne coupée.
- Étiquettes : une seule étiquette de gare au maximum (la plus chargée), plus le nom du lieu. Étiquette sur pastille papier (remplissage `--papier`, sans contour, marge 3 unités). Noms formatés par la même fonction que le reste de l'app (« Gare de Lyon », « Gare d'Austerlitz »).
- Légende : bande blanche sous la carte, filet haut `--trait`, hauteur 32 px. Quatre entrées avec les mêmes formes que la carte : point (habituel), point bleu (calme), carré orange (+25 %), carré rouge (+60 %). Pas de chevauchement avec les lignes.
- Pied de carte : « Île-de-France, gares du réseau IDFM » en gris 11 px.
- Accessibilité : chaque gare chargée est focalisable (tabIndex 0, role button, aria-label « <nom>, +X % par rapport à l'habitude »). Infobulle ouverte aussi au toucher.

## 4. Trajet (traveler)

- Une étape de marche est un seul élément : puce `.marche` (glyphe piéton 9 × 12, texte « À pied · ≈ 13 min », hauteur 24 px, nowrap, flex none). Libellé « estimé » en micro si la durée est calculée (80 m/min).
- Noms des arrêts sur une ligne, distance en gris 12 px dessous (« environ 1 km », arrondie à 100 m). Une seule arrondie, pour l'en-tête et le détail.
- Grille d'étape : `24px minmax(0,1fr) auto`. `.de-a` : nowrap, ellipse.
- Options : le temps est l'élément le plus grand (24 px, 700, tabulaire). Rang plein seulement pour la meilleure option ouverte (22 px). Option bloquée : contour pointillé `--pale`, sans opacité.
- Action « Suivre ce trajet » : bouton texte bleu 13 px, 650, en bas à droite de la carte dépliée. Le bouton plein n'existe que sur l'onglet MissTram.
- Icônes : SVG en grille de 4 px. Inverser : deux flèches pixel empilées (14 px). Envoyer : flèche pixel. Onglets : trajet (deux carrés reliés), MissTram (tête du chat), Ce soir (un carré plein). Aucun glyphe unicode (⇅, →, ■).
- Puces de ligne : couleurs officielles, texte encre en micro.

## 5. Opérateur (operator)

- Bandeau : mascotte une seule fois. Scénarios (Concert, Match, Pluie, Férié, Panne) : puces nettes, état actif évident.
- « Comment c'est décidé » : libellés en français (le déclencheur, les étapes). Liste des étapes visible par défaut. Requête SQL et appel d'outil derrière un repli « Requête », monospace 11,5 px, fermé. Ligne coût, durée et métriques Langfuse conservée. Le mot « (injected) » est retiré ; la source s'affiche « Scénario de démonstration ».
- « À valider » : la prévision est écrite une fois, dans l'en-tête de section, « 1,4 × habituel (médian), 1,7 × (q90) », 13 px gris. Les cartes ne la répètent pas.
- Choix : contrôle segmenté de deux boutons, hauteur 34 px, « Pire probable » et « Cas médian », nombre d'entrées en micro. Étiquette « conseillé » sur l'option recommandée.
- Carte décidée : pleine opacité, filet haut encre de 3 px et ligne d'état. Pas de fondu.
- Pied : « 1 868 820 validations réelles · 707 gares · prévisions Timestral ». Aucun pourcentage d'erreur sans commande affichée. Le test sur 14 jours va dans le panneau « Comment c'est décidé ».
- Compteur d'un élément de liste : fond encre, texte blanc (pas d'orange).
- Toast de succès : fond encre, petit carré orange comme seule marque.

## 6. Honnêteté

- Toute valeur estimée porte la puce « estimé » (micro, `--gris`, majuscules). Cela concerne les durées de marche, les « ≈ » et les prévisions non confirmées par le planificateur.
- Aucun chiffre inventé. Un chiffre affiché a une source citée dans la même zone ou dans le panneau de décision.
- Rien n'est envoyé pour de vrai (bac à sable). Le texte le dit là où une action semble partir.

## 7. États et règles

- Vide : une phrase, pas d'illustration supplémentaire.
- Chargement : squelette en filets `--trait`, pas de pulsation.
- Erreur : texte encre, une action. Pas de rouge hors état débordé.
- Contrôles : hauteur minimale 34 px en tactile, 32 px en bureau. Focus visible (contour bleu 2 px).

## 8. Interdit

Dégradés, verre, ombres portées décoratives, bordure latérale colorée sur les cartes, emoji, point d'exclamation, majuscules hors micro-libellés, rouge hors état débordé, orange hors gare chargée, texte en `--pale`, glyphes unicode pour les icônes.
