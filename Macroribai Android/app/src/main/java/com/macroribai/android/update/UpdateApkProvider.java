package com.macroribai.android.update;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import android.system.Os;
import android.system.OsConstants;
import android.system.ErrnoException;

/** Read-only grant for exactly the downloaded APK; no user files or directories are shared. */
public final class UpdateApkProvider extends ContentProvider {
    public static Uri uri(Context context) {
        UpdateManager.State state=UpdateManager.get(context).snapshot();
        if(state.available==null||!state.downloadedVerified)throw new IllegalStateException("No verified update available");
        return new Uri.Builder().scheme("content").authority(context.getPackageName()+".updates")
                .appendPath("apk").appendPath(state.available.sha256).appendPath("candidate.apk").build();
    }
    private File resolve(Uri uri) throws FileNotFoundException {
        Context context=getContext();
        if(context==null||!"content".equals(uri.getScheme())||!(context.getPackageName()+".updates").equals(uri.getAuthority())
            ||uri.getQuery()!=null||uri.getFragment()!=null||uri.getPathSegments().size()!=3
            ||!"apk".equals(uri.getPathSegments().get(0))||!uri.getPathSegments().get(1).matches("[0-9a-f]{64}")
            ||!"candidate.apk".equals(uri.getLastPathSegment()))throw new FileNotFoundException("Unknown update file");
        File file=new File(context.getFilesDir(),"updates/candidate.apk");
        if(!file.isFile())throw new FileNotFoundException("Update APK is unavailable");
        return file;
    }
    @Override public boolean onCreate(){return true;}
    @Override public String getType(Uri uri){
        try{resolve(uri);return "application/vnd.android.package-archive";}
        catch(FileNotFoundException e){throw new IllegalArgumentException(e.getMessage());}
    }
    @Override public ParcelFileDescriptor openFile(Uri uri,String mode) throws FileNotFoundException {
        if(!"r".equals(mode))throw new FileNotFoundException("Update access is read-only");
        ParcelFileDescriptor file=ParcelFileDescriptor.open(resolve(uri),ParcelFileDescriptor.MODE_READ_ONLY);
        try{
            // Hash the exact opened descriptor. An old URI grant cannot become
            // access to a different APK after the candidate file is replaced.
            MessageDigest hash=MessageDigest.getInstance("SHA-256");
            long read=0;
            try(ParcelFileDescriptor.AutoCloseInputStream input=new ParcelFileDescriptor.AutoCloseInputStream(ParcelFileDescriptor.dup(file.getFileDescriptor()))){
                byte[] buffer=new byte[64*1024];
                for(int n;(n=input.read(buffer))!=-1;){read+=n;if(read>UpdateManager.MAX_APK_BYTES)throw new IOException("APK exceeds update budget");hash.update(buffer,0,n);}
            }
            StringBuilder actual=new StringBuilder();for(byte value:hash.digest())actual.append(String.format(java.util.Locale.ROOT,"%02x",value&255));
            if(!actual.toString().equals(uri.getPathSegments().get(1)))throw new IOException("This update grant no longer matches the APK");
            Os.lseek(file.getFileDescriptor(),0,OsConstants.SEEK_SET);
            return file;
        }catch(IOException|NoSuchAlgorithmException|ErrnoException e){
            try{file.close();}catch(IOException ignored){}
            throw new FileNotFoundException("Update file could not be verified");
        }
    }
    @Override public Cursor query(Uri uri,String[] projection,String selection,String[] args,String sortOrder){
        try{
            File file=resolve(uri);
            String[] columns=projection==null?new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE}:projection;
            MatrixCursor cursor=new MatrixCursor(columns);Object[] row=new Object[columns.length];
            for(int i=0;i<columns.length;i++){
                if(OpenableColumns.DISPLAY_NAME.equals(columns[i]))row[i]="Macroribai-update.apk";
                else if(OpenableColumns.SIZE.equals(columns[i]))row[i]=file.length();
            }
            cursor.addRow(row);return cursor;
        }catch(FileNotFoundException e){throw new IllegalArgumentException(e.getMessage());}
    }
    @Override public Uri insert(Uri uri,ContentValues values){throw new UnsupportedOperationException("Read only");}
    @Override public int update(Uri uri,ContentValues values,String selection,String[] args){throw new UnsupportedOperationException("Read only");}
    @Override public int delete(Uri uri,String selection,String[] args){throw new UnsupportedOperationException("Read only");}
}
