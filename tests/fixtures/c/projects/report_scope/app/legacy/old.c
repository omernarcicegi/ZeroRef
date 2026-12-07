extern int gReadInLegacy;
extern int gWrittenInLegacy;
int gLegacyUnused;

int legacy(void)
{
    gWrittenInLegacy = 1;
    return gReadInLegacy;
}
