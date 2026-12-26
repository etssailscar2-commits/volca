# VOLCA CUT — Mode CNC avec récupération des chutes

## Commandes de l'interface
- **CNC** : nesting MaxRects limité aux dimensions de la machine.
- **SCIE** : conserve le moteur de coupe guillotine OptiCut existant.
- Les champs de dimensions CNC sont affichés sous les deux boutons et sauvegardés dans `machine_cnc.json` dans le dossier de configuration utilisateur.

## Dimensions CNC par défaut
- Largeur travers : **2 000 mm**
- Longueur / course : **3 000 mm**

Les dimensions sont modifiables. La largeur de la feuille configurée doit être inférieure ou égale à la largeur CNC. Si elle la dépasse, le logiciel affiche une erreur au lieu de produire un plan impossible à usiner.

**Axes fixes : la feuille brute ne pivote jamais.** Sa largeur reste sa largeur et sa longueur reste sa longueur. Seules les pièces peuvent pivoter, selon les règles de sens des fibres et le paramètre de rotation.

## Récupération automatique des chutes
Pour une feuille brute de 1 830 × 3 660 mm et une course CNC de 3 000 mm :
1. Le moteur nest les pièces dans une zone maximale de 1 830 × 3 000 mm.
2. Il relève la position de fin de la pièce la plus éloignée sur l'axe de course.
3. Il place le trait de séparation à `fin_de_la_dernière_pièce + MARGE`.
4. Il calcule la chute avec `longueur_brute - position_du_trait`.
5. Il relance le nesting sur cette chute pour les pièces restantes.
6. Il répète l'opération tant qu'il reste des pièces et une chute exploitable.

**Le trait de séparation utilise uniquement la MARGE existante dans les réglages. Le KERF n'est pas ajouté à cette position.** Le KERF et l'espacement continuent de s'appliquer normalement à l'écartement entre les pièces dans le nesting.

### Exemple vérifié
Avec une dernière pièce qui se termine à 2 800 mm et une marge de 20 mm :
- Trait de séparation : **2 820 mm**
- Chute : `3 660 - 2 820 = 840 mm`
- La zone de chute de 840 mm est utilisée pour nester les pièces restantes.

Les feuilles générées sont redimensionnées à la longueur réelle de séparation. Les exports DXF, EPS et PDF reprennent cette longueur et matérialisent le trait CNC séparément : calque `CNC_COUPE` dans le DXF, trait discontinu dans l'EPS et dans le PDF. Chaque zone conserve aussi sa position de départ et la position globale de sa coupe sur la feuille brute.

## Tests
8 tests automatiques couvrent les points suivants : calcul de coupe avec MARGE, indépendance du KERF, récupération de chute, répétition sur plusieurs zones, quantités dupliquées, interdiction de pivoter la feuille, et présence du trait CNC dans les exports DXF/EPS.

Depuis le dossier `nest` :
```bash
python -m unittest discover -s tests -v
```

## Génération G-code (nouveau)

Le menu **Fichier > Générer G-code CNC (ISO générique)** et le bouton
**Générer G-code** créent un fichier `.nc` par feuille calculée. Le générateur
produit les opérations LED, rainure, détourage des panneaux et, si elle existe,
la ligne de séparation CNC. Les trajectoires utilisent les coordonnées de la
feuille en millimètres, avec `G21`, `G90`, `G17` et des passes Z successives.

Les paramètres (Z sécurité, profondeur, pas de passe, avances, profondeurs LED
et rainure, vitesse broche) sont demandés à chaque export. La vitesse broche est
à zéro par défaut : aucun démarrage automatique de broche n'est envoyé.

**Limites de cette première version :** post-processeur ISO générique, pas de
compensation automatique du rayon d'outil, pas de languettes de maintien, pas
de gestion automatique des aspirations/bridages ni de palpage du zéro pièce.
Le détourage est tracé sur le contour nominal. Le fichier doit donc être
simulé et adapté au contrôleur exact avant toute utilisation sur la CNC.

## Origine DXF et contrôle des limites (mise à jour)

- Le repère du DXF est en millimètres, origine au coin inférieur gauche de la feuille : (0,0).
- Les insertions de blocs utilisent les coordonnées de placement réelles; les géométries internes restent locales au bloc.
- L'export DXF refuse désormais toute pièce avec coordonnées négatives ou dépassant les dimensions de la feuille.
- Dans ArtCAM 2018, lors de l'importation DXF, désactiver l'option **« Centrer dans le modèle »** si l'on veut conserver le zéro machine/feuille en bas à gauche. Cette option recentre volontairement le dessin et peut afficher des minima négatifs égaux à environ la moitié des dimensions (ex. -915 pour une largeur de 1830 mm).

## Contrôle G-code supplémentaire

Après génération, chaque coordonnée X/Y émise est contrôlée indépendamment et le fichier est refusé si un mouvement sort de l'enveloppe XY de la feuille. Ce contrôle ne remplace pas la définition du zéro pièce, des limites réelles machine, des offsets, du bridage, de la compensation outil ni la validation du post-processeur du contrôleur.

## Gestion des feuilles plus larges que la course X

Le moteur CNC peut maintenant répartir une feuille dont la largeur physique dépasse la course X en bandes successives. Chaque bande est nestée dans la largeur machine disponible ; sa limite de séparation est calculée après la dernière pièce placée + MARGE (le KERF ne modifie pas cette cote). Les coordonnées des exports DXF et G-code restent locales à la bande. Le G-code indique le décalage X global à appliquer lors du repositionnement physique de la feuille.

La feuille brute ne pivote jamais. Le repositionnement doit être réalisé et bridé physiquement par l'opérateur. Si la feuille dépasse simultanément les courses X et Y, le moteur refuse encore ce cas avec un message explicite : le repositionnement croisé en deux axes n'est pas pris en charge dans cette version.


### Visualiseur DXF

Le visualiseur DXF multi-feuilles utilise `ezdxf` pour lire les entités et développer les blocs INSERT (avec transformations). Installer la dépendance si nécessaire : `python -m pip install ezdxf`. L’import reste en lecture seule et ne modifie pas le nesting.
