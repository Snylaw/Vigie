; Installateur par utilisateur, sans droit administrateur. À la fin, Vigie demande une fois pour toutes l'accord de Windows (acces.py) ; un refus n'empêche rien.
; Fabriqué par outils/fabriquer.py, qui passe VERSION, SOURCE et SORTIE.
Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
!define NOM "Vigie"
!define EXE "${NOM}.exe"
!define CLE "Software\Microsoft\Windows\CurrentVersion\Uninstall\Vigie"
; Nom de l'outil jusqu'à la version 2.0.0.
!define ANCIENNE_CLE "Software\Microsoft\Windows\CurrentVersion\Uninstall\SurveilleMaConnexion"

Name "${NOM}"
OutFile "${SORTIE}"
InstallDir "$LOCALAPPDATA\Programs\Vigie"
RequestExecutionLevel user
SetCompressor /SOLID lzma
AllowSkipFiles off  ; jamais une installation où il manque un fichier
BrandingText "${NOM} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${NOM}"
VIAddVersionKey "FileDescription" "Installation de ${NOM}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Usage personnel"

!define MUI_ICON "..\ressources\icone.ico"
!define MUI_UNICON "..\ressources\icone.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Lancer ${NOM}"
!define MUI_DIRECTORYPAGE_TEXT_TOP "Choisis où installer Vigie, puis clique sur Installer.$\r$\n$\r$\nSi elle est déjà sur ce PC, son dossier actuel est proposé. Choisis-en un autre pour la déplacer : tes mesures sont gardées."
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE DossierChoisi
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "French"

Var profil  ; « SURVEILLE_PROFIL », pour les essais : rien de commun avec la vraie Vigie
Var choisi  ; dossier choisi à l'écran, ou vide
Var ancienne  ; dossier de la version déjà installée, ou vide

Function .onInit
  ReadEnvStr $profil "SURVEILLE_PROFIL"
  ReadRegStr $0 HKCU "${CLE}$profil" "DisplayIcon"
  ${If} $0 != ""
    ${GetParent} "$0" $ancienne
    ; Proposer son dossier, sauf si un autre est demandé avec « /D= ».
    ${If} ${FileExists} "$ancienne\${EXE}"
    ${AndIf} $INSTDIR == "$LOCALAPPDATA\Programs\Vigie"
      StrCpy $INSTDIR $ancienne
    ${EndIf}
  ${EndIf}
FunctionEnd

Function DossierChoisi
  ; Un dossier qui contient déjà autre chose : Vigie s'y fait le sien.
  ${IfNot} ${FileExists} "$INSTDIR\${EXE}"
    ${DirState} "$INSTDIR" $0
    ${If} $0 = 1
      StrCpy $INSTDIR "$INSTDIR\Vigie"
    ${EndIf}
  ${EndIf}
  ClearErrors
  CreateDirectory "$INSTDIR"
  FileOpen $0 "$INSTDIR\essai.tmp" w
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONEXCLAMATION "Windows ne laisse pas Vigie s'installer ici :$\r$\n$INSTDIR$\r$\n$\r$\nCe dossier est réservé à l'administrateur. Choisis-en un autre, par exemple sur un autre disque ou dans tes documents."
    Abort
  ${EndIf}
  FileClose $0
  Delete "$INSTDIR\essai.tmp"
  StrCpy $choisi $INSTDIR  ; après cette page, NSIS reprend le texte tapé
FunctionEnd

; Mise à jour lancée depuis Vigie (« /MAJ=1 », voir maj.py) : la rouvrir après.
Function Rouvrir
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/MAJ=" $R1
  IfErrors +2
    Exec '"$INSTDIR\${EXE}"'
FunctionEnd

; Copie interrompue (disque plein, antivirus, bouton Annuler) : remettre la version d'avant.
Function .onInstFailed
  IfFileExists "$INSTDIR\_ancien\${EXE}" 0 fin
  SetOutPath "$TEMP"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\${EXE}"
  Rename "$INSTDIR\_ancien\${EXE}" "$INSTDIR\${EXE}"
  Rename "$INSTDIR\_ancien" "$INSTDIR\_internal"
  fin:
FunctionEnd

Section
  ${If} $choisi != ""
    StrCpy $INSTDIR $choisi
  ${EndIf}
  ; Demander à la version en place de se fermer (WM_QUITTER, dans plateau.py), sans la lancer : elle peut être abîmée.
  FindWindow $0 "Vigie$profil.Plateau"
  IntCmp $0 0 +2
    SendMessage $0 0x8003 0 0 /TIMEOUT=2000
  ; Ses fichiers sont mis de côté d'un bloc : Windows refuse tant qu'un seul est utilisé, et rien n'a alors changé.
  ; Elle met quelques secondes à finir, et les mesures d'administrateur une de plus.
  RMDir /r "$INSTDIR\_ancien"
  StrCpy $2 0
  attendre:
    ClearErrors
    IfFileExists "$INSTDIR\${EXE}" 0 libre
    FileOpen $3 "$INSTDIR\${EXE}" a
    IfErrors occupe
    FileClose $3
  libre:
    IfFileExists "$INSTDIR\_internal\*.*" 0 pret
    Rename "$INSTDIR\_internal" "$INSTDIR\_ancien"
    IfErrors occupe pret
  occupe:
    IntOp $2 $2 + 1
    IntCmp $2 60 bloque 0 bloque
    Sleep 250
    Goto attendre
  bloque:
    Call Rouvrir
    MessageBox MB_OK|MB_ICONEXCLAMATION "Vigie est encore ouverte. Clic droit sur son icône près de l'heure, puis « Quitter complètement », et relance l'installation.$\r$\n$\r$\nSi ça ne suffit pas, redémarre le PC avant de réessayer. Rien n'a été modifié." /SD IDOK
    Abort "Vigie est encore ouverte : rien n'a été modifié."
  pret:
  CreateDirectory "$INSTDIR\_ancien"
  Rename "$INSTDIR\${EXE}" "$INSTDIR\_ancien\${EXE}"
  SetOutPath "$INSTDIR"
  File /r "${SOURCE}\*.*"
  RMDir /r "$INSTDIR\_ancien"
  WriteUninstaller "$INSTDIR\Desinstaller.exe"
  ExecWait '"$INSTDIR\${EXE}" --installer'
  ; « --installer » vient de reprendre les mesures et les raccourcis : retirer l'ancienne version.
  ReadRegStr $0 HKCU "${ANCIENNE_CLE}" "DisplayIcon"
  ${If} $0 != ""
    ${GetParent} "$0" $1
    ${If} ${FileExists} "$1\Desinstaller.exe"
      ExecWait '"$1\Desinstaller.exe" /S _?=$1'
      Delete "$1\Desinstaller.exe"
      RMDir "$1"
    ${EndIf}
  ${EndIf}
  ; Installée ailleurs qu'avant : retirer l'autre, sans lancer son désinstallateur, qui effacerait les raccourcis tout neufs.
  ${If} $ancienne != ""
  ${AndIf} $ancienne != $INSTDIR
  ${AndIf} ${FileExists} "$ancienne\${EXE}"
    StrCpy $2 0
    ${Do}
      ClearErrors
      Delete "$ancienne\${EXE}"
      ${IfNot} ${Errors}
        ${ExitDo}
      ${EndIf}
      Sleep 250
      IntOp $2 $2 + 1
    ${LoopUntil} $2 = 40
    RMDir /r "$ancienne\_internal"
    Delete "$ancienne\Desinstaller.exe"
    RMDir "$ancienne"
  ${EndIf}
  WriteRegStr HKCU "${CLE}$profil" "DisplayName" "${NOM}"
  WriteRegStr HKCU "${CLE}$profil" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${CLE}$profil" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${CLE}$profil" "UninstallString" '"$INSTDIR\Desinstaller.exe"'
  WriteRegDWORD HKCU "${CLE}$profil" "NoModify" 1
  WriteRegDWORD HKCU "${CLE}$profil" "NoRepair" 1
  ; Tout est en place : l'accord de Windows, s'il ne l'a pas déjà donné. Jamais dans une installation silencieuse.
  IfSilent +2
    ExecWait '"$INSTDIR\${EXE}" --demander-acces $HWNDPARENT'
  Call Rouvrir
SectionEnd

Section "Uninstall"
  ReadEnvStr $profil "SURVEILLE_PROFIL"
  ; Abîmée, elle ne se lancerait pas : retirer alors ses raccourcis soi-même.
  ${If} ${FileExists} "$INSTDIR\_internal\base_library.zip"
    ExecWait '"$INSTDIR\${EXE}" --desinstaller'
  ${EndIf}
  Delete "$SMSTARTUP\Vigie$profil.lnk"
  Delete "$SMPROGRAMS\Vigie$profil.lnk"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\Desinstaller.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${CLE}$profil"
  MessageBox MB_YESNO|MB_DEFBUTTON2 "Supprimer aussi les mesures enregistrées ?" /SD IDNO IDNO fin
    RMDir /r "$LOCALAPPDATA\Vigie$profil"
  fin:
SectionEnd
