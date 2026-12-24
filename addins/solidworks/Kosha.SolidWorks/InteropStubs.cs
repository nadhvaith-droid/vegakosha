// SPDX-License-Identifier: Apache-2.0
// Minimal compile-time COM interop stubs compiled only when -p:UseInteropStubs=true
// (allows building Kosha.SolidWorks in CI without a local SolidWorks installation).
#pragma warning disable IDE1006, CS0067

namespace SolidWorks.Interop.swconst
{
    public enum swDocumentTypes_e { swDocNONE = 0, swDocPART = 1, swDocASSEMBLY = 2, swDocDRAWING = 3 }
    public enum swCustomInfoType_e { swCustomInfoText = 30 }
    public enum swCustomPropertyAddOption_e { swCustomPropertyReplaceValue = 1 }
    public enum swUserPreferenceToggle_e { swSTLBinaryFormat = 1, swSTLComponentsIntoOneFile = 2 }
    public enum swUserPreferenceIntegerValue_e { swSTLQuality = 1, swExportStlUnits = 2 }
    public enum swSTLQuality_e { swSTLQuality_Coarse = 1 }
    public enum swLengthUnit_e { swMM = 0 }
    public enum swSaveAsVersion_e { swSaveAsCurrentVersion = 0 }
    public enum swSaveAsOptions_e { swSaveAsOptions_Silent = 1, swSaveAsOptions_Copy = 2 }
    public enum swOpenDocOptions_e { swOpenDocOptions_Silent = 1 }
    public enum swRenameDocumentError_e { swRenameDocumentError_None = 0 }
    public enum swCommandItemType_e { swMenuItem = 1, swToolbarItem = 2 }
    public enum swCommandTabButtonTextDisplay_e { swCommandTabButton_TextBelow = 2, swCommandTabButton_TextHorizontal = 4 }
    public enum swCommandTabButtonFlyoutStyle_e { swCommandTabButton_NoFlyout = 1 }
}

namespace SolidWorks.Interop.swpublished
{
    public interface ISwAddin
    {
        bool ConnectToSW(object ThisSW, int Cookie);
        bool DisconnectFromSW();
    }
}

namespace SolidWorks.Interop.sldworks
{
    public delegate int DSldWorksEvents_ActiveDocChangeNotifyEventHandler();
    public delegate int DSldWorksEvents_FileOpenPostNotifyEventHandler(string FileName);

    public interface ISldWorks
    {
        object ActiveDoc { get; }
        string RevisionNumber();
        bool SetAddinCallbackInfo2(long ModuleHandle, object AddinCallbacks, int Cookie);
        TaskpaneView CreateTaskpaneView2(string Bitmap, string ToolTip);
        TaskpaneView CreateTaskpaneView3(object ImageList, string ToolTip);
        void SetUserPreferenceToggle(int UserPreferenceToggle, bool Value);
        void SetUserPreferenceIntegerValue(int UserPreferenceValue, int Value);
        void CloseDoc(string Name);
        ModelDoc2 OpenDoc6(string FileName, int Type, int Options, string Configuration, ref int Errors, ref int Warnings);
        bool ReplaceReferencedDocument(string ReferencingDocument, string ReferencedDocument, string NewReference);
        ICommandManager GetCommandManager(int Cookie);
    }

    public interface ICommandManager
    {
        ICommandGroup CreateCommandGroup2(int UserID, string Title, string ToolTip, string Hint, int Position, bool IgnorePreviousVersion, ref int Errors);
        CommandTab GetCommandTab(int DocumentType, string TabName);
        CommandTab AddCommandTab(int DocumentType, string TabName);
        bool RemoveCommandTab(CommandTab TabToRemove);
        int RemoveCommandGroup2(int UserID, bool RuntimeOnly);
    }

    public interface ICommandGroup
    {
        object MainIconList { get; set; }
        object IconList { get; set; }
        bool HasToolbar { get; set; }
        bool HasMenu { get; set; }
        int AddCommandItem2(string Name, int Position, string HintString, string ToolTip, int ImageListIndex, string CallbackFunction, string EnableMethod, int UserID, int MenuTBOption);
        bool Activate();
        int get_CommandID(int CommandIndex);
    }

    public interface CommandTab
    {
        CommandTabBox AddCommandTabBox();
    }

    public interface CommandTabBox
    {
        bool AddCommands(object CommandIDs, object TextDisplayStyles);
    }

    public interface SldWorks : ISldWorks
    {
        event DSldWorksEvents_ActiveDocChangeNotifyEventHandler ActiveDocChangeNotify;
        event DSldWorksEvents_FileOpenPostNotifyEventHandler FileOpenPostNotify;
    }

    public interface TaskpaneView
    {
        bool DisplayWindowFromHandlex64(long WindowHandle);
        bool DeleteView();
    }

    public interface Configuration { string Name { get; } }
    public interface ConfigurationManager { Configuration ActiveConfiguration { get; } }

    public interface CustomPropertyManager
    {
        object GetNames();
        int Get6(string FieldName, bool UseCached, out string ValOut, out string ResolvedValOut, out bool WasResolved, out bool LinkToProperty);
        int Add3(string FieldName, int FieldType, string FieldValue, int OverwriteExisting);
    }

    public interface MassProperty
    {
        double Mass { get; }
        double Volume { get; }
        double SurfaceArea { get; }
    }

    public interface ModelDocExtension
    {
        CustomPropertyManager get_CustomPropertyManager(string ConfigName);
        MassProperty CreateMassProperty();
        bool SaveAs(string Name, int Version, int Options, object ExportData, ref int Errors, ref int Warnings);
        int RenameDocument(string NewName);
    }

    public interface ModelDoc2
    {
        int GetType();
        string GetPathName();
        string GetTitle();
        bool GetSaveFlag();
        bool Save3(int Options, ref int Errors, ref int Warnings);
        ConfigurationManager ConfigurationManager { get; }
        ModelDocExtension Extension { get; }
    }

    public interface PartDoc : ModelDoc2
    {
        string GetMaterialPropertyName2(string ConfigName, out string Database);
        object GetPartBox(bool VisualOnly);
    }

    public interface AssemblyDoc : ModelDoc2
    {
        object GetBox(int Options);
        int ResolveAllLightWeightComponents(bool PromptUser);
        object GetComponents(bool TopLevelOnly);
    }

    public interface Component2
    {
        bool IsSuppressed();
        bool IsEnvelope();
        bool ExcludeFromBOM { get; }
        bool IsVirtual { get; }
        string GetPathName();
        string ReferencedConfiguration { get; }
        ModelDoc2 GetModelDoc2();
    }
}
