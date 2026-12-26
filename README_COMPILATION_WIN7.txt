VOLCA CUT - Windows 7 SP1 32 bits
=================================

CE PAQUET N'EST PAS L'EXE FINAL. Il contient le projet et la chaine de compilation.

Compilation locale :
- Utiliser Windows et Python 3.8.10 32 bits sur le PC de compilation.
- Lancer CONSTRUIRE_EXE_WIN7_32BIT.bat.
- Le fichier produit sera dist\VOLCA_CUT.exe.

Compilation GitHub Actions :
- Copier le contenu de ce dossier dans le depot GitHub et pousser sur main/master.
- Ouvrir l'onglet Actions, lancer "Build VOLCA CUT Windows 7 32-bit" si besoin.
- Telecharger l'artefact VOLCA_CUT-Windows7-SP1-32bit.

L'EXE est construit avec un interpreteur Python x86 integre. Le PC cible n'a pas
a installer Python. La compilation et le test de lancement sur Windows 7 restent
a effectuer : un build sur Windows 10/11 ne prouve pas a lui seul la compatibilite
avec chaque installation Windows 7.

Dependances epinglees pour rester sur des versions Python 3.8 / x86.
